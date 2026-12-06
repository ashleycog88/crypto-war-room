"""Phase 11 Part B: read-only Telegram commands (REQ-1110..1118), read through the idea-drop polling."""
import copy
import html
import time

SORRY = "Sorry — I couldn't get that right now, try again in a few minutes."
LATE = "(sent late — I was restarting)"
LATE_MAX_S = 3 * 3600  # older ones get one "missed" line instead of a reply
RATE_N, RATE_S = 10, 60
HELP = ["🤖 Commands (read-only — none of them change anything):",
        "/status — is the bot working: last scan, data, AI, recorder, scout, watchdog",
        "/ideas — the ideas you sent this week and what the scout did with them",
        "/calendar — the 📅 Coming up block",
        "/watch — the paper-watch results (after fees)",
        "/plan — the short real-money safety checklist",
        "/callers — the 🎯 Caller Arena board: top 10, bottom 5, crowd books, spend (/analysts shows the same)",
        "/caller <name> — one caller's scorecard, link, status and last 3 calls",
        "/calls — the last 10 paper bets on callers' calls (/calls all adds the not-scorable ones)",
        "/check <coin> — due-diligence dossier: renamed coin? float, unlocks, holders, contract, track record "
        "(≤ 10 a day; ticker, name or contract address; info only)",
        "/lab — the 🧪 Idea Lab: ideas tried, families, best near miss, paper-watch candidates",
        "/proving — the 🏁 Proving Ground scoreboard (paper books, rules vs AI)",
        "/brief — the latest 🧠 4-hourly market brief",
        "/help — this list"]
PLAN = ["🛟 Real-money checklist (full version: PLAYBOOK.md)",
        "1. Only a strategy marked ✅ Ready. Nothing else, ever.",
        "2. Start with $100 of the $500 for the first month.",
        "3. Risk 1% of the account per trade. Max 3 open trades.",
        "4. Leverage 2x at most, never above the lab's number.",
        "5. Isolated margin, one-way mode.",
        "6. Put the stop-loss on the exchange when you enter.",
        "7. Down 3% today → stop for the day. Down 6% this week → stop for the week.",
        "8. Live result below the test's worst 10% → stop the strategy.",
        "8b. Gap risk: a price can jump past your stop (AEVO fell 16% in one hour). Tickets are sized so even a jump "
        "to 2× the stop distance loses at most 2× the planned risk, and liquidation stays beyond that.",
        "9. Take profits off the exchange regularly.",
        "10. Binance: 2FA, anti-phishing code, withdrawal whitelist. Never share or create API keys for the bot.",
        "Your decision — the bot never places trades."]
SPOT_CORE = ["🧺 Spot core (measured on BTC/ETH 2018-01 → 2026-11, Phase 13 lab)",
             "• Buy BTC (and ETH if you want) on a fixed schedule; weekly and monthly ended the same (BTC 4.8× the money).",
             "• Optional: buy double when Fear & Greed ≤ 20 — a small help (BTC 4.9× vs 4.8× per dollar).",
             "• One lump sum at the 2018 top ended 5.7× but sat under water 1,021 days and fell to 0.23× of the money; "
             "weekly buying was under water at most 366 days.",
             "• Expect falls of 75–80% in value on the way. Only money you will not need for years. Never leverage the core.",
             "• Experiments: none passed yet — trading strategies stay paper-only until one is ✅ Ready.",
             "Before tax — tax rules depend on your country; frequent trading is often taxed more. Education, not financial advice."]
COMMANDS = ("/status", "/ideas", "/calendar", "/watch", "/plan", "/analysts", "/check", "/lab", "/proving", "/brief",
            "/callers", "/caller", "/calls", "/help")


def parse(text):
    """'/watch@MyBot extra' → '/watch'; anything else starting with '/' → '/help' (REQ-1115)."""
    c = (text or "").strip().split()[0].split("@")[0].lower() if (text or "").strip() else ""
    return c if c in COMMANDS else "/help"


def is_command(text):
    return isinstance(text, str) and text.strip().startswith("/")


class Snapshot:
    """The bot seen through a deep copy of its state: builders may mark things 'announced' on the copy only (Q-112)."""
    def __init__(self, bot):
        self._bot, self.state = bot, copy.deepcopy(bot.state)
        ai = getattr(bot, "ai", None)
        if ai is not None and hasattr(ai, "q"):  # the AI reviewer shares state["ai_quota"]: give it the copy
            self.ai = copy.copy(ai)
            self.ai.q = self.state.setdefault("ai_quota", copy.deepcopy(ai.q))

    def recorder_status(self, now):
        """Cached only: a command never waits for the network on the main thread (Q-115)."""
        return (getattr(self._bot, "recorder", None) or {}).get("status")

    def __getattr__(self, k):
        attr = getattr(type(self._bot), k, None)
        if callable(attr):
            return attr.__get__(self)
        return getattr(self._bot, k)


def build(bot, cmd, now, fmt_time):
    v = Snapshot(bot)
    if cmd == "/status":
        last = int(v.state.get("last_cycle_time") or 0)
        out = [f"🛰 Status — last scan {fmt_time(last) if last else 'not yet'}"
               + (f" ({int((now - last) // 60)} min ago)" if last else "")]
        text = v.status_text(now)
        out.append(text)
        if "Fast 5-minute trades" not in text:
            out.append("⚡ Fast 5-minute trades: " + ("on" if v.cfg.fast_trades else "off"))
        return out
    if cmd == "/ideas":
        return ideas_lines(v.state.get("idea_drop") or {}, (v.scout_status(now) or {}).get("ideas") or [], now, fmt_time)
    if cmd == "/calendar":
        import coming_up
        return [html.escape(x, quote=False) for x in coming_up.block(getattr(bot, "cal_data", None), now)] \
            if v.cfg.calendar else ["📅 Calendar is turned off."]
    if cmd == "/watch":
        out = v.paper_watch_lines(now) + v.scout_watch_lines(now) + v.listing_watch_lines(now)
        return out or ["🔬 Nothing is being paper-watched right now."]
    if cmd == "/plan":
        return PLAN[:-1] + [""] + SPOT_CORE + [""] + PLAN[-1:]
    if cmd == "/lab":  # Phase 13c REQ-1746: owner chat only (idea_drop ignores every other chat); cached, no network
        import idealab_text as idealab
        return [html.escape(x, quote=False) for x in idealab.lines(getattr(v, "idealab_status", None))]
    if cmd in ("/proving", "/brief"):  # Phase 13g REQ-2041/2042: cached proving status, no network
        import proving_text as pt
        st = getattr(v, "proving_status", None)
        return [html.escape(x, quote=False) for x in (pt.detail(st, now) if cmd == "/proving" else pt.brief_lines(st))]
    if cmd in ("/callers", "/analysts", "/calls"):  # Phase 13h REQ-2160..2163: cached arena status, no network
        import caller_text as ct
        st = getattr(v, "callers_status", None)
        return [html.escape(str(x), quote=False) for x in (ct.calls_lines(st) if cmd == "/calls" else ct.board(st, now))]
    return list(HELP)


def caller_cmd(bot, name):
    """/caller <name> (REQ-2161 / 2164): cached status only."""
    import caller_text as ct
    if not name.strip():
        return ["Send /caller <name>, e.g. /caller CredibleCrypto. Try /callers for the board."]
    return [html.escape(str(x), quote=False) for x in ct.caller_lines(getattr(bot, "callers_status", None), name.strip())]


def ideas_lines(st, scout_ideas, now, fmt_time):
    """This week's idea drops (texts escaped — they are the user's own words echoed back) + the scout's status."""
    by = {str(x.get("drop")): x.get("status", "queued") for x in scout_ideas if isinstance(x, dict)}
    week = [d for d in st.get("recent", []) if now - d.get("t", 0) < 7 * 86400]
    if not week:
        return ["💡 No ideas sent this week. Send a link or a strategy description to add one."]
    out = [f"💡 Your ideas this week ({len(week)}):"]
    for d in week[-20:]:
        out.append(f"• {fmt_time(d['t'])}: {html.escape(d.get('title', ''))} — {html.escape(by.get(str(d['id']), 'queued'))}")
    return out


def take(bot, now, started, fmt_time, sent_times):
    """Answer queued commands (main thread, no network). Returns reply texts; commands older than 3 hours get one
    "missed" line in total; over-rate ones wait for the next read.
    `sent_times` is the in-memory list of reply times (the rate limit is not saved state)."""
    st = bot.state.get("idea_drop") or {}
    q = st.pop("cmds", None) or []
    out, wait, missed = [], [], 0
    for c in q:
        age = now - c.get("t", now)
        if age > LATE_MAX_S:
            missed += 1
            continue
        sent_times[:] = [x for x in sent_times if now - x < RATE_S]
        if len(sent_times) >= RATE_N:
            wait.append(c)  # over 10 a minute: kept for the next poll
            continue
        cmd = parse(c.get("text", ""))
        t0 = time.time()
        try:
            if cmd == "/check":  # queues a background dossier; the reply is only "checking…" (REQ-1500)
                import dossier_job
                text = dossier_job.request(bot, " ".join(c.get("text", "").split()[1:]), now)
            elif cmd == "/caller":
                text = "\n".join(caller_cmd(bot, " ".join(c.get("text", "").split()[1:])))
            elif cmd == "/calls" and "all" in c.get("text", "").lower().split()[1:]:
                import caller_text as ct  # REQ-2162: '/calls all' adds the not-scorable rows
                text = "\n".join(html.escape(x, quote=False) for x in ct.calls_lines(getattr(bot, "callers_status", None), True))
            else:
                text = "\n".join(build(bot, cmd, now, fmt_time))
        except Exception:
            text = SORRY
        if c.get("t", now) < started:
            text = LATE + "\n" + text
        sent_times.append(now)
        out.append({"text": text[:4000], "cmd": cmd, "build_s": time.time() - t0})
    if missed:
        out.append({"text": f"Missed {missed} command(s) while the bot was down — send again", "cmd": "missed",
                    "build_s": 0.0})
    if wait:
        st["cmds"] = wait
    return out
