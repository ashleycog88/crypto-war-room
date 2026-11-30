"""Phase 10 shared definitions used by the Event Lab (event_lab.py) and the live bot (coming_up.py, listing_watch.py):
one copy of the listing-short rule and of the Binance announcement parsers. Light imports only (live bot)."""
import html
import re
from datetime import datetime

DAY, H = 86_400_000, 3_600_000
# The near-miss rule, pre-registered in Phase 10 on the HODLer / Launchpool / Megadrop listing effect:
# short from day 1 after the first trade through day 30, plain variant (no stop), Phase 7 4h-bar entries.
LISTING_SHORT = {"type": "listing_airdrop", "w": [1, 30], "side": -1, "variant": "plain"}
TG_URL = "https://t.me/s/binance_announcements"
LIST_RE = re.compile(r"^Binance Will List\b|^Introducing .*\bon Binance (?:HODLer Airdrops|Launchpool|Megadrop)", re.I)
NOT_LISTING = re.compile(r"\b(?:Earn|Margin|Convert|Buy Crypto|Collateral|bStocks|Futures|Options|Alpha)\b", re.I)
TICKER_RE = re.compile(r"\(([A-Z0-9]{2,12})\)")


def ceil4(t):
    """The Phase 7 engine enters at a 4h bar open: the first one at or after the signal."""
    return int(-(-int(t) // (4 * H)) * 4 * H)


def window_times(day0, announce_t, a, b, late=False):
    """(entry signal time, exit time) for an event window a..b days around day0 — never before the public knew."""
    sig = ceil4(max(int(day0 + a * DAY), int(announce_t) + 1))
    return sig + (DAY if late else 0), int(day0 + (b + 1) * DAY)


def tg_posts(page):
    """Public Telegram web preview → [(utc ms, first line of the post)] (newest last), plus the 'before' cursor."""
    out = []
    for body, ts in re.findall(r'<div class="tgme_widget_message_text js-message_text" dir="auto">(.*?)</div>.*?'
                               r'<time datetime="([^"]+)"', page, re.S):
        text = html.unescape(re.sub(r"<br\s*/?>", "\n", body))
        text = re.sub(r"<[^>]+>", "", text).strip()
        out.append((int(datetime.fromisoformat(ts).timestamp() * 1000), text.split("\n")[0].strip()))
    cur = re.findall(r"\?before=(\d+)", page)
    return out, (int(cur[0]) if cur else None)


def listing_coins(title):
    """Coins a title announces as a new Binance spot listing (incl. HODLer / Launchpool / Megadrop) → (coins, launch)."""
    if not LIST_RE.search(title) or (title.startswith("Binance Will List") and NOT_LISTING.search(title.split(" with ")[0])):
        return [], False
    launch = bool(re.search(r"HODLer|Launchpool|Megadrop", title, re.I))
    return [t.upper() for t in dict.fromkeys(TICKER_RE.findall(title))], launch
