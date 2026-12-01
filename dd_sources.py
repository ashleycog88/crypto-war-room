"""Phase 13a: live public sources for the dossier (runs in a background thread — never on the bot's main thread).
Keyless: CoinGecko, Binance announcements + product list, GoPlus, Google News RSS, crypto-fundraising.info,
DefiLlama's free emissions dataset. AI extraction (unlocks / swap terms / market maker) stays inside gemini_cost."""
import html
import json
import re
import time
import xml.etree.ElementTree as ET

import dossier as dd

CG = "https://api.coingecko.com/api/v3"
PAPRIKA = "https://api.coinpaprika.com/v1"
PAPRIKA_PLATFORMS = {"eth-ethereum": "ethereum", "bnb-binance-coin": "binance-smart-chain", "arb-arbitrum": "arbitrum-one",
                     "sol-solana": "solana", "base-base": "base", "matic-polygon": "polygon-pos",
                     "pol-polygon-ecosystem-token": "polygon-pos", "op-optimism": "optimistic-ethereum",
                     "avax-avalanche": "avalanche"}  # ids from api.coinpaprika.com/v1/contracts (checked 2026-12-01)
DOC_LINK = re.compile(r"docs?\.|gitbook|/docs?\b|whitepaper|litepaper", re.I)
ADDR_LINK = re.compile(r"address|contract|deployment", re.I)
SUB_LINK = re.compile(r"token|treasury|vesting|allocation|distribution|multisig|wallet", re.I)
BACKOFF = (0, 10, 30)  # seconds between tries on HTTP 429; Retry-After is honoured up to 60 s
CMS = "https://www.binance.com/bapi/composite/v1/public/cms/article"
GOPLUS = "https://api.gopluslabs.io/api/v1"
LLAMA = "https://defillama-datasets.llama.fi/emissionsIndex"
UA = {"User-Agent": "Mozilla/5.0 (war-room research bot)"}
GOPLUS_GAP_S = 2.5  # free tier ~30 calls/min: stay well under; code 4029 = rate limited -> ❔
_cache = {}


class RateLimited(RuntimeError):
    pass


def cached(key, ttl, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    v = fn()
    _cache[key] = (time.time(), v)
    return v


def article_text(body):
    """Binance CMS article body (JSON node tree or HTML) -> plain text."""
    acc = []

    def walk(n):
        if isinstance(n, dict):
            if n.get("node") == "text":
                acc.append(n.get("text", ""))
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    try:
        walk(json.loads(body))
        t = " ".join(acc)
    except (ValueError, TypeError):
        t = re.sub(r"<[^>]+>", " ", body or "")
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def parse_fundraising(page, url):
    t = re.sub(r"<(script|style).*?</(script|style)>", " ", page, flags=re.S)
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t))
    rounds = [{"date": d, "usd": float(a) if a.isdigit() else None, "type": k.strip()}
              for d, a, k in re.findall(r"Raised ([A-Z][a-z]{2} \d{4}) (\d+|TBD) ([A-Za-z ]{2,30}?) Details", t)]
    ex = re.search(r"\(ex ([^)]{2,40})\)", t[:400])
    return {"rounds": rounds, "ex_name": ex.group(1) if ex else None, "url": url, "date": time.strftime("%Y-%m-%d")}


def parse_rss(xml_text):
    out = []
    for it in ET.fromstring(xml_text).iter("item"):
        ts = it.findtext("pubDate") or ""
        try:
            t = time.mktime(time.strptime(ts[5:25], "%d %b %Y %H:%M:%S")) - time.timezone
        except ValueError:
            t = None
        out.append({"title": it.findtext("title") or "", "url": it.findtext("link") or "", "t": t,
                    "source": (it.find("source").text if it.find("source") is not None else "news")})
    return out


def llama_events(doc, coin, now):
    """Upcoming cliff unlocks for this coin from DefiLlama's free emissions dataset (a current snapshot, NOT point in
    time: live dossiers only; the lab uses only the recorder's dated weekly snapshots of it)."""
    sym, name = coin["symbol"].upper(), coin["name"].lower()
    out = []
    for q in doc.get("data") or []:
        qs = ((q.get("tokenPrice") or [{}])[0].get("symbol") or "").upper()
        if qs != sym and (q.get("name") or "").lower() != name:
            continue
        for e in q.get("events") or []:
            t = e.get("timestamp") or 0
            if e.get("unlockType") == "cliff" and t >= now:
                out.append({"t": int(t), "amount": sum(x or 0 for x in e.get("noOfTokens") or [0]),
                            "who": ", ".join(e.get("category") or []) if isinstance(e.get("category"), list)
                            else e.get("category") or "", "src": "DefiLlama emissions dataset",
                            "src_date": time.strftime("%Y-%m-%d", time.gmtime(now))})
    return out


class Live:
    """One dossier's sources. `ai(prompt) -> text` is the ledger-checked Gemini call (None = AI off)."""

    def __init__(self, get, ai=None, now=None, labels=None, wallet_line=None, llama=True):
        self.get, self.ai, self.now, self._labels = get, ai, now or time.time(), labels
        self.wallet_line_text, self.llama, self._texts, self.last_gp = wallet_line, llama, {}, 0.0
        self.sleep = None  # tests inject a fake

    def today(self):
        return time.strftime("%Y-%m-%d", time.gmtime(self.now))

    def wallet_line(self):
        return self.wallet_line_text or "❔ wallet alerts off — no Etherscan key"

    def labels(self):
        return self._labels or {}

    def j(self, url, params=None, timeout=20):
        key = f"j:{url}:{sorted((params or {}).items())}"
        if url.startswith(CG) and key in _cache and time.time() - _cache[key][0] < 1800:
            return _cache[key][1]
        retry, r = url.startswith((CG, PAPRIKA)), None  # keyless limits: back off, then give up (-> CoinPaprika or ❔)
        for i, wait in enumerate(BACKOFF):
            if i:
                ra = (getattr(r, "headers", None) or {}).get("Retry-After")
                (self.sleep or time.sleep)(min(60, int(ra)) if ra and str(ra).isdigit() else wait)
            r = self.get(url, params=params, headers=UA, timeout=timeout)
            if r.status_code != 429 or not retry:
                break
        if r.status_code == 200 and url.startswith(CG):
            _cache[key] = (time.time(), r.json())
        if r.status_code == 429:
            raise RateLimited(f"HTTP 429 {url.split('/')[2]}")
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code} {url.split('/')[2]}")
        return r.json()

    # identify / coin (CoinGecko; CoinPaprika when CoinGecko's keyless limit says no)
    def search(self, q):
        try:
            return self.j(f"{CG}/search", {"query": q}).get("coins") or []
        except RateLimited:
            got = self.j(f"{PAPRIKA}/search/", {"q": q, "c": "currencies", "limit": 10}).get("currencies") or []
            return [{"id": "paprika:" + c["id"], "symbol": c["symbol"], "name": c["name"],
                     "market_cap_rank": c.get("rank") or None} for c in got]

    def coin_by_contract(self, addr):
        limited = False
        for plat in (["solana"] if not addr.startswith("0x") else list(dd.EVM_CHAINS)):
            try:
                return self.j(f"{CG}/coins/{plat}/contract/{addr}")["id"]
            except RateLimited:
                limited = True
                break
            except Exception:
                continue
        if limited:  # CoinGecko still says 429 after the backoff: CoinPaprika's contract lookup instead
            for pp, plat in PAPRIKA_PLATFORMS.items():
                if (plat == "solana") != (not addr.startswith("0x")):
                    continue
                try:
                    return "paprika:" + self.j(f"{PAPRIKA}/contracts/{pp}/{addr.lower() if addr.startswith('0x') else addr}")["id"]
                except RateLimited:
                    break
                except Exception:
                    continue
        return None

    def coin(self, cid, as_of=None):
        if cid.startswith("paprika:"):
            return self.paprika_coin(cid.split(":", 1)[1])
        c = self.j(f"{CG}/coins/{cid}", {"localization": "false", "tickers": "false", "community_data": "false",
                                         "developer_data": "false"})
        md = c.get("market_data") or {}
        links = c.get("links") or {}
        return {"id": cid, "name": c.get("name", cid), "symbol": c.get("symbol", ""),
                "description": (c.get("description") or {}).get("en", "")[:4000],
                "links": [x for k in ("homepage", "announcement_url", "official_forum_url") for x in links.get(k) or [] if x]
                + ([links["whitepaper"]] if links.get("whitepaper") else []),
                "platforms": c.get("platforms") or {},
                "market_data": {"circulating_supply": md.get("circulating_supply"), "total_supply": md.get("total_supply"),
                                "max_supply": md.get("max_supply"), "market_cap": (md.get("market_cap") or {}).get("usd"),
                                "fdv": (md.get("fully_diluted_valuation") or {}).get("usd"),
                                "price": (md.get("current_price") or {}).get("usd"), "src": "CoinGecko",
                                "date": self.today()}}

    def paprika_coin(self, pid):
        c, t = self.j(f"{PAPRIKA}/coins/{pid}"), self.j(f"{PAPRIKA}/tickers/{pid}")
        q = (t.get("quotes") or {}).get("USD") or {}
        plat = {PAPRIKA_PLATFORMS.get(x.get("platform"), x.get("platform")): x.get("contract")
                for x in c.get("contracts") or [] if x.get("contract")}
        links = [u for k in ("website", "explorer") for u in (c.get("links") or {}).get(k) or []] + \
            [x["url"] for x in c.get("links_extended") or [] if x.get("type") in ("website", "whitepaper") and x.get("url")]
        px, mc, full = q.get("price"), q.get("market_cap"), t.get("max_supply") or t.get("total_supply")
        circ = t.get("circulating_supply") or (mc / px if mc and px else None)  # CoinPaprika's market cap = circ × price
        return {"id": f"paprika:{pid}", "name": c.get("name", pid), "symbol": c.get("symbol", ""),
                "description": (c.get("description") or "")[:4000], "description_src": "CoinPaprika description",
                "links": links, "platforms": plat,
                "market_data": {"circulating_supply": circ, "total_supply": t.get("total_supply"),
                                "max_supply": t.get("max_supply") or None, "market_cap": mc,
                                "fdv": full * px if full and px else None, "price": px, "src": "CoinPaprika",
                                "date": self.today()}}

    # Binance
    def titles(self):
        def fetch():
            out = []
            for cat in (48, 49):
                for page in (1, 2, 3):
                    j = self.j(f"{CMS}/list/query", {"type": 1, "catalogId": cat, "pageNo": page, "pageSize": 50})
                    out += [{"code": a["code"], "title": a["title"], "t": (a.get("releaseDate") or 0) / 1000}
                            for a in j["data"]["catalogs"][0]["articles"]]
            return out
        return cached("bn_titles", 3600, fetch)

    def announcements(self, sym, name):
        pat = re.compile(rf"\({re.escape(sym)}\)|\b{re.escape(name)}\b", re.I)
        rows = [dict(a, url=f"https://www.binance.com/en/support/announcement/{a['code']}")
                for a in self.titles() if pat.search(a["title"])]
        return rows

    def text(self, code):
        if code not in self._texts:
            d = self.j(f"{CMS}/detail/query", {"articleCode": code})["data"]
            self._texts[code] = article_text(d.get("body"))
        return self._texts[code]

    def binance_tags(self, sym):
        prods = cached("bn_products", 3600, lambda: self.j(
            "https://www.binance.com/bapi/asset/v2/public/asset-service/product/get-products")["data"])
        hit = [p for p in prods if p.get("b") == sym and p.get("q") == "USDT"]
        return (hit[0].get("tags") or []) if hit else None

    # GoPlus
    def _gp(self, url, params):
        wait = GOPLUS_GAP_S - (time.time() - self.last_gp)
        if wait > 0:
            time.sleep(wait)
        self.last_gp = time.time()
        j = self.j(url, params)
        if j.get("code") == 4029:
            raise RateLimited("GoPlus rate limit (4029)")
        if j.get("code") != 1:
            raise RuntimeError(f"GoPlus code {j.get('code')}")
        res = j.get("result") or {}
        return next(iter(res.values()), {}) if res else {}

    def goplus(self, chain_id, addr):
        return self._gp(f"{GOPLUS}/token_security/{chain_id}", {"contract_addresses": addr})

    def goplus_solana(self, addr):
        return self._gp(f"{GOPLUS}/solana/token_security", {"contract_addresses": addr})

    # news / fundraising
    def news(self, name, sym):
        q = f'"{name}" crypto' + (f" OR {sym}" if sym else "")
        r = self.get("https://news.google.com/rss/search", params={"q": q, "hl": "en-US", "gl": "US", "ceid": "US:en"},
                     headers=UA, timeout=20)
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code} news.google.com")
        return parse_rss(r.text)

    def fundraising(self, name):
        def fetch():
            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            url = f"https://crypto-fundraising.info/projects/{slug}/"
            r = self.get(url, headers=UA, timeout=20)
            return parse_fundraising(r.text, url) if r.status_code == 200 else None
        return cached(f"cfi:{name}", 6 * 3600, fetch)

    def old_coin_drawdown(self, old_sym, old_name, as_of):
        hits = [c for c in self.search(old_name or old_sym) if (old_sym and c.get("symbol", "").upper() == old_sym.upper())
                or (not old_sym and old_name and c.get("name", "").lower() == old_name.lower())]
        if not hits or hits[0]["id"].startswith("paprika:"):
            return (old_sym, None)
        md = self.j(f"{CG}/coins/{hits[0]['id']}", {"localization": "false", "tickers": "false"}).get("market_data") or {}
        ath, last = (md.get("ath") or {}).get("usd"), (md.get("current_price") or {}).get("usd")
        return (hits[0].get("symbol", "").upper(), (1 - last / ath) * 100 if ath and last else None)

    # wallets named in Binance announcements / project docs (data only, no AI)
    def project_pages(self, coin, cap=6, budget_s=40):
        """The coin's homepage / docs / whitepaper (HTML, ≤ cap pages, ≤ budget_s in all) and their address /
        contract / token / treasury / vesting sub-pages first -> [(url, text)]. Link text is kept next to an explorer
        address inside a link."""
        from urllib.parse import urljoin, urlparse
        t0, seen, pages = time.time(), set(), []
        queue = [(3, u) for u in coin.get("links") or [] if u.startswith("http") and not u.lower().endswith(".pdf")][:3]
        maps = set()
        while queue and len(pages) < cap and time.time() - t0 < budget_s:
            queue.sort(key=lambda x: x[0])
            _p, u = queue.pop(0)
            if u in seen:
                continue
            seen.add(u)
            pu = urlparse(u)
            if pu.netloc not in maps and DOC_LINK.search(u) and time.time() - t0 < budget_s / 2:  # docs sites hide deep pages in JS menus: their sitemap
                maps.add(pu.netloc)
                queue += [(0 if ADDR_LINK.search(x) else 1, x) for x in self.sitemap(f"{pu.scheme}://{pu.netloc}")
                          if x not in seen and (ADDR_LINK.search(urlparse(x).path) or SUB_LINK.search(urlparse(x).path))][:30]
            try:
                r = self.get(u, headers=UA, timeout=8)
            except Exception:
                continue
            if r.status_code != 200 or "html" not in ((getattr(r, "headers", None) or {}).get("content-type") or "html"):
                continue
            h = r.text[:600_000]
            h = re.sub(r'<a [^>]*href="[^"]*?(0x[0-9a-fA-F]{40})[^"]*"[^>]*>(.*?)</a>', r" \2 \1 ", h, flags=re.S | re.I)
            pages.append((u, re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", re.sub(
                r"(?is)<(script|style).*?</\1>", " ", h))))))
            host = urlparse(u).netloc.split(".", 1)[-1] if urlparse(u).netloc.count(".") > 1 else urlparse(u).netloc
            for link in re.findall(r'href="([^"#]+)"', h):
                full = urljoin(u, link)
                pu = urlparse(full)
                if full in seen or full.lower().endswith(".pdf") or not pu.netloc.endswith(host):
                    continue
                if ADDR_LINK.search(pu.path):
                    queue.append((0, full))
                elif SUB_LINK.search(pu.path):
                    queue.append((1, full))
                elif DOC_LINK.search(full):
                    queue.append((2, full))
        return pages

    def sitemap(self, base):
        locs = []
        for url in (f"{base}/sitemap.xml",):
            try:
                r = self.get(url, headers=UA, timeout=8)
            except Exception:
                return []
            if r.status_code != 200:
                return []
            got = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r.text[:2_000_000])
            for x in got:
                if x.endswith(".xml") and len(locs) < 2000:  # a sitemap index: read its first two maps
                    try:
                        locs += re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", self.get(x, headers=UA, timeout=8).text[:2_000_000])
                    except Exception:
                        pass
                    if sum(1 for y in got[:got.index(x) + 1] if y.endswith(".xml")) >= 2:
                        break
                else:
                    locs.append(x)
        return locs

    def doc_wallets(self, coin):
        """-> {addr: label}: 'probable <role> wallet, source: <doc link>' (REQ-1562 wording)."""
        import wallets as wl
        skip = [v for v in (coin.get("platforms") or {}).values() if v]
        out = {}
        for url, _d, text in self._docs(coin, None):
            out.update({a: v for a, v in wl.doc_wallets(text, url, skip).items() if a not in out})
        for url, text in self.project_pages(coin):
            out.update({a: v for a, v in wl.doc_wallets(text, url, skip).items() if a not in out})
        return dict(list(out.items())[:wl.DOC_WALLETS_CAP])

    # AI extraction (with citations); every call is ledger-checked by self.ai
    def _docs(self, coin, as_of):
        rows = [a for a in self.announcements(coin["symbol"].upper(), coin["name"]) if not as_of or a["t"] <= as_of]
        out = []
        for a in rows[:3]:
            try:
                out.append((a["url"], time.strftime("%Y-%m-%d", time.gmtime(a["t"])), self.text(a["code"])[:6000]))
            except Exception:
                continue
        return out

    def _extract(self, coin, as_of):
        key = f"ai:{coin['id']}:{as_of}"
        if key in self._texts:
            return self._texts[key]
        docs = self._docs(coin, as_of)
        if not self.ai or not docs:
            self._texts[key] = None
            return None
        prompt = ("From these documents only, extract JSON {\"unlocks\":[{\"date\":\"YYYY-MM-DD\",\"amount\":number,"
                  "\"who\":str,\"doc\":n}],\"swap\":{\"ratio\":str,\"lockup\":str,\"doc\":n}|null,"
                  "\"market_maker\":{\"name\":str,\"doc\":n}|null}. Only organisations, never a person's name. "
                  "Use null when not stated.\n\n" + "\n\n".join(f"[doc {i}] {u} ({d})\n{t}" for i, (u, d, t) in enumerate(docs)))
        txt = self.ai(prompt)
        m = re.search(r"\{.*\}", txt or "", re.S)
        try:
            v = json.loads(m.group(0)) if m else None
        except ValueError:
            v = None
        self._texts[key] = (v, docs) if v else None
        return self._texts[key]

    def unlock_sources(self, coin, as_of):
        def ai_rows():
            got = self._extract(coin, as_of)
            if got is None:
                raise RuntimeError("AI off, money cap reached, or no announcement text" if self.ai is None else
                                   "no unlock in the announcements")
            v, docs = got
            out = []
            for u in v.get("unlocks") or []:
                try:
                    t = time.mktime(time.strptime(u["date"], "%Y-%m-%d")) - time.timezone
                except (KeyError, TypeError, ValueError):
                    continue
                d = docs[int(u.get("doc") or 0)] if docs else ("?", "?", "")
                out.append({"t": t, "amount": u.get("amount"), "who": u.get("who") or "", "src": d[0], "src_date": d[1]})
            return out
        srcs = [("Binance announcements (AI extraction)", ai_rows)]
        if self.llama and not as_of:
            srcs.append(("DefiLlama emissions dataset", lambda: llama_events(
                cached("llama", 24 * 3600, lambda: self.j(LLAMA, timeout=120)), coin, self.now)))
        return srcs

    def swap_terms(self, coin, found, as_of):
        got = self._extract(coin, as_of)
        sw = (got[0].get("swap") if got else None) or {}
        return {k: v for k, v in sw.items() if k in ("ratio", "lockup") and v}

    def market_maker(self, coin, as_of):
        got = self._extract(coin, as_of)
        mm = (got[0].get("market_maker") if got else None) or {}
        if not mm.get("name"):
            return None
        d = got[1][int(mm.get("doc") or 0)]
        return {"name": mm["name"], "src": d[0], "date": d[1]}
