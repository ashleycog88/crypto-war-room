"""Phase 13 Part I (REQ-1390..1392): the standard "trade intent" record. Records only — this phase sends 0 orders
from an intent (the trade engine is Phase 14)."""
TAX_NOTE = "before tax — tax rules depend on your country; frequent trading is often taxed more"
VENUES = ("binance_spot", "hyperliquid_perp")
KEEP = 40
FIELDS = ("strategy", "venue", "symbol", "side", "entry_type", "entry", "stop", "targets", "size_rule", "leverage",
          "max_hold_h", "signal_t", "created_t")


def make(strategy, venue, symbol, side, entry_type, entry, stop=None, targets=(), size_rule="", leverage=1,
         max_hold_h=None, signal_t=None, created_t=None):
    if venue not in VENUES or side not in ("LONG", "SHORT", "BUY", "SELL"):
        raise ValueError(f"bad intent {venue} {side}")
    return {"strategy": strategy, "venue": venue, "symbol": symbol, "side": side, "entry_type": entry_type,
            "entry": None if entry is None else float(entry), "stop": None if stop is None else float(stop),
            "targets": [float(x) for x in targets or ()], "size_rule": size_rule, "leverage": leverage,
            "max_hold_h": max_hold_h, "signal_t": None if signal_t is None else int(signal_t),
            "created_t": None if created_t is None else int(created_t), "orders_sent": 0}


def add(st, rec):
    """Append once (same strategy + symbol + side + signal time = the same intent)."""
    box = st.setdefault("intents", [])
    key = (rec["strategy"], rec["symbol"], rec["side"], rec["signal_t"])
    if not any((r["strategy"], r["symbol"], r["side"], r["signal_t"]) == key for r in box):
        box.append(rec)
        del box[:-KEEP]
    return box
