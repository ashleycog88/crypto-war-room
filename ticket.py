"""Phase 11 Part D: trade tickets for strategies in "✅ Ready" (REQ-1132..1134). Same isolated-margin liquidation
math as the lab engine (liq_math), Binance maintenance tiers from lab_meta/bn_meta.json.gz."""
import gzip
import json
import os

import liq_math as lm

META = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lab_meta", "bn_meta.json.gz")
DEFAULT_TIERS = [(0, 10 ** 12, 0.025, 0, 20)]  # unknown symbol: the lab's default first tier (2.5%, 20x)
END = "Your decision — the bot never places trades."
ZONE = 0.002  # entry zone ± 0.2% around the signal price
GAP = 2.0  # Phase 13a REQ-1595: a jump past the stop to GAP × its distance (AEVO −16% in an hour) (interpreted)
_tiers = {}


def tiers(coin):
    if not _tiers:
        try:
            _tiers.update({k: v.get("tiers") for k, v in json.load(gzip.open(META)).items()})
        except (OSError, ValueError):
            _tiers["_none"] = None
    return _tiers.get(f"{coin}USDT") or DEFAULT_TIERS


def plan(side, entry, stop, account, risk_pct, max_lev, lab_lev, tier_list):
    """Position for `risk_pct` of `account` lost at the stop; the highest leverage ≤ min(MAX_LEVERAGE, lab, venue)
    whose liquidation lies beyond the stop. None when no allowed leverage qualifies."""
    sg = 1 if side == "LONG" else -1
    dist = sg * (entry - stop) / entry
    if dist <= 0:
        return None
    notional = account * risk_pct / 100 / dist
    row = lm.tier_row(tier_list, notional)
    cap = int(max(1, min(max_lev, lab_lev, row[4])))
    for lev in range(cap, 0, -1):
        margin = notional / lev
        d = lm.liq_dist(side, lev, row[2], row[3] / notional)
        if d > GAP * dist and margin <= account:  # liquidation beyond even a 2× gap past the stop
            liq = entry * (1 - d) if side == "LONG" else entry * (1 + d)
            return {"side": side, "entry": entry, "stop": stop, "stop_pct": dist * 100, "notional": notional,
                    "qty": notional / entry, "margin": margin, "lev": lev, "liq": liq, "mmr": row[2], "cap": cap}
    return None


def fmt(x):
    return f"{x:,.2f}" if x >= 1 else f"{x:.4g}"


def lines(name, coin, side, entry, stop, cfg, lab_lev=1):
    """Ticket lines for one signal (plain text, HTML-safe)."""
    acct, risk, mx = cfg.account_usd, cfg.risk_pct, cfg.max_leverage
    head = f"🎫 Trade ticket — {name}: {side} {coin}"
    p = plan(side, entry, stop, acct, risk, mx, lab_lev, tiers(coin))
    if p is None:
        return [head, "   skip — too risky at any allowed leverage", "   " + END]
    return [head,
            f"   Entry zone: {fmt(entry * (1 - ZONE))} – {fmt(entry * (1 + ZONE))}",
            f"   Stop: {fmt(stop)} ({p['stop_pct']:.1f}% away) — place it on the exchange when you enter",
            f"   Size: ${p['notional']:,.2f} position ({p['qty']:.6g} {coin}) · margin ${p['margin']:,.2f} · "
            f"{p['lev']}x isolated (limit {p['cap']}x)",
            f"   Risk: ${acct * risk / 100:,.2f} = {risk:g}% of ${acct:,.0f} if the stop is hit",
            f"   Gap risk: if the price jumps past your stop by 2× its distance (like AEVO's −16% in one hour), you "
            f"lose ${p['notional'] * GAP * p['stop_pct'] / 100:,.2f} (≤ 2× the planned risk; liquidation is beyond that)",
            (f"   Liquidation: {fmt(p['liq'])} — beyond the stop ✅" if p["liq"] > 0 else
             "   Liquidation: none at 1x for a long (it would need the price to reach 0) — beyond the stop ✅"),
            "   " + END]
