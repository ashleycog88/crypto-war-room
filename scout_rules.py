"""Phase 8 scout rule cards: a declarative rule definition (pure data, never code) built only from the lab's
whitelisted building blocks, validated against a strict schema, and evaluated by two independent code paths.

Rule definition (JSON):
  {"tf": "1d"|"4h", "long": [cond, ...] | null, "short": [cond, ...] | null,
   "exit": {"hold_days": 1..30, "stop_atr": x|null, "target_r": x|null, "trail_atr": x|null,
            "exit_long": [cond]|null, "exit_short": [cond]|null}}
  cond    = {"a": operand, "op": ">"|"<"|"cross_above"|"cross_below", "b": operand}   (all conds AND)
  operand = number | {"x": block, "n": int, "k": float, "tf": "4h"|"1d"|"1w", "lag": int}
"""
import math

import numpy as np
import pandas as pd

import swing_lab as sl

H4, DAY = sl.H4, sl.DAY
TF_MS = {"4h": H4, "1d": DAY, "1w": 7 * DAY}
BLOCKS = {  # name → (needs n, default n, uses k, default k)
    "close": (False, 0, False, 0), "open": (False, 0, False, 0), "high": (False, 0, False, 0),
    "low": (False, 0, False, 0), "volume": (False, 0, False, 0),
    "ema": (True, 20, False, 0), "sma": (True, 20, False, 0), "rsi": (True, 14, False, 0),
    "atr": (True, 14, False, 0), "atr_pct": (True, 14, False, 0), "adx": (True, 14, False, 0),
    "macd": (False, 0, False, 0), "macd_signal": (False, 0, False, 0), "macd_hist": (False, 0, False, 0),
    "bb_upper": (True, 20, True, 2.0), "bb_lower": (True, 20, True, 2.0), "bb_mid": (True, 20, False, 0),
    "donchian_high": (True, 20, False, 0), "donchian_low": (True, 20, False, 0),
    "volume_sma": (True, 20, False, 0), "ret": (True, 1, False, 0), "funding": (True, 3, False, 0),
    "btc_close": (False, 0, False, 0), "btc_ema": (True, 50, False, 0), "btc_sma": (True, 50, False, 0),
    "btc_ret": (True, 30, False, 0),
    "ema_ribbon": (True, 5, False, 0),  # 13c seed (QuantifyCrypto idea): 11 EMAs n,2n..11n, % of fast>slow pairs, 0–100
}
RIBBON = 11
OPS = (">", "<", "cross_above", "cross_below")
EXIT_NUM = {"stop_atr": (0.3, 10.0), "target_r": (0.5, 10.0), "trail_atr": (0.3, 10.0)}


class RuleError(ValueError):
    """The rule is not testable; message = plain reason (e.g. 'needs ichimoku')."""


def _num(v, lo, hi, what):
    if type(v) not in (int, float) or (type(v) is int and abs(v) > 10 ** 12):
        raise RuleError(f"bad {what}")
    if not math.isfinite(v) or not lo <= v <= hi:
        raise RuleError(f"bad {what}")
    return float(v)


def _operand(o):
    if isinstance(o, (int, float)) and not isinstance(o, bool):
        return _num(o, -1e9, 1e9, "number")
    if not isinstance(o, dict) or set(o) - {"x", "n", "k", "tf", "lag"}:
        raise RuleError("bad operand")
    x = o.get("x")
    if not isinstance(x, str) or x not in BLOCKS:
        raise RuleError(f"needs {str(x)[:40]}")
    need_n, dn, need_k, dk = BLOCKS[x]
    out = {"x": x}
    if need_n:
        n = o.get("n", dn)
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 400:
            raise RuleError("bad period")
        out["n"] = n
    if need_k:
        out["k"] = _num(o.get("k", dk), 0.1, 10, "band width")
    tf = o.get("tf")
    if x == "funding" and (tf is not None or o.get("lag")):
        raise RuleError("bad funding operand (no timeframe or lag)")
    if tf is not None:
        if not isinstance(tf, str) or tf not in TF_MS:
            raise RuleError(f"needs {str(tf)[:12]} timeframe")
        out["tf"] = tf
    lag = o.get("lag", 0)
    if isinstance(lag, bool) or not isinstance(lag, int) or not 0 <= lag <= 10:
        raise RuleError("bad lag")
    if lag:
        out["lag"] = lag
    return out


def _conds(cs, what):
    if cs is None:
        return None
    if not isinstance(cs, list) or not 1 <= len(cs) <= 8:
        raise RuleError(f"bad {what}")
    out = []
    for c in cs:
        if not isinstance(c, dict) or set(c) != {"a", "op", "b"} or c["op"] not in OPS:
            raise RuleError(f"bad {what}")
        a, b = _operand(c["a"]), _operand(c["b"])
        if isinstance(a, float) and isinstance(b, float):
            raise RuleError(f"bad {what}")
        out.append({"a": a, "op": c["op"], "b": b})
    return out


def validate(rule):
    """Clean copy of a rule definition, or RuleError. Only plain JSON data passes; nothing is ever executed."""
    if not isinstance(rule, dict) or set(rule) - {"tf", "long", "short", "exit"}:
        raise RuleError("not a rule definition")
    tf = rule.get("tf")
    if not isinstance(tf, str) or tf not in ("1d", "4h"):
        raise RuleError("too fast for us" if tf in ("1m", "3m", "5m", "15m", "30m", "1h", "2h") else "needs a 4h/1d timeframe")
    lo, sh = _conds(rule.get("long"), "long entry"), _conds(rule.get("short"), "short entry")
    if not lo and not sh:
        raise RuleError("no entry rule")
    ex = rule.get("exit")
    if not isinstance(ex, dict) or set(ex) - {"hold_days", "stop_atr", "target_r", "trail_atr", "exit_long", "exit_short"}:
        raise RuleError("bad exit")
    hd = ex.get("hold_days")
    if isinstance(hd, bool) or not isinstance(hd, int) or not 1 <= hd <= 30:
        raise RuleError("too fast for us" if isinstance(hd, (int, float)) and not isinstance(hd, bool) and hd < 1
                        else "needs a hold time of 1–30 days")
    e = {"hold_days": hd}
    for k, (a, b) in EXIT_NUM.items():
        if ex.get(k) is not None:
            e[k] = _num(ex[k], a, b, k)
    if "target_r" in e and "stop_atr" not in e:
        raise RuleError("target needs a stop")
    for k in ("exit_long", "exit_short"):
        if ex.get(k) is not None:
            e[k] = _conds(ex[k], k)
    return {"tf": tf, "long": lo, "short": sh, "exit": e}


# ---------------------------------------------------------------- path 1: numpy (uses the lab's indicators)
def _bars(s, tf):
    if tf == "4h":
        b = s.b4
    elif tf == "1d":
        b = s.b1
    else:
        return sl.cache(s, "wk", lambda: _weekly(s.b1))
    return b


def _weekly(b1):
    """Complete Monday–Sunday weeks from daily bars: [t, o, h, l, c, v]."""
    if not len(b1):
        return np.zeros((0, 6))
    wk = ((b1[:, 0] // DAY).astype(np.int64) + 3) // 7
    cut = np.nonzero(np.diff(wk))[0] + 1
    st, en = np.concatenate([[0], cut]), np.concatenate([cut, [len(b1)]])
    full = (en - st == 7) & (b1[en - 1, 0] - b1[st, 0] == 6 * DAY)
    out = np.column_stack([b1[st, 0], b1[st, 1], np.maximum.reduceat(b1[:, 2], st), np.minimum.reduceat(b1[:, 3], st),
                           b1[en - 1, 4], np.add.reduceat(b1[:, 5], st)])
    return out[full]


def _raw(b, x, n, k, s=None, close_t=None):
    o, h, lo, c, v = b[:, 1], b[:, 2], b[:, 3], b[:, 4], b[:, 5]
    if x in ("close", "btc_close"):
        return c
    if x == "open":
        return o
    if x == "high":
        return h
    if x == "low":
        return lo
    if x == "volume":
        return v
    if x in ("ema", "btc_ema"):
        return sl.ema(c, n)
    if x == "ema_ribbon":
        E = np.vstack([sl.ema(c, n * i) for i in range(1, RIBBON + 1)])
        up = sum((E[i] > E[j]).astype(float) for i in range(RIBBON) for j in range(i + 1, RIBBON))
        out = up / (RIBBON * (RIBBON - 1) / 2) * 100
        out[np.isnan(E).any(axis=0)] = np.nan
        return out
    if x in ("sma", "btc_sma", "bb_mid"):
        return sl.sma(c, n)
    if x == "rsi":
        return sl.rsi(c, n)
    if x == "atr":
        return sl.atr(b, n)
    if x == "atr_pct":
        return sl.atr(b, n) / c * 100
    if x == "adx":
        return sl.adx(b, n)
    if x.startswith("macd"):
        m = sl.ema(c, 12) - sl.ema(c, 26)
        sig = sl.ema(np.nan_to_num(m), 9)
        return {"macd": m, "macd_signal": sig, "macd_hist": m - sig}[x]
    if x in ("bb_upper", "bb_lower"):
        sd = np.full(len(c), np.nan)
        if len(c) >= n:
            sd[n - 1:] = np.std(np.lib.stride_tricks.sliding_window_view(c, n), axis=1)
        return sl.sma(c, n) + (k if x == "bb_upper" else -k) * sd
    if x == "donchian_high":
        return sl.roll_prior(h, n, np.max)
    if x == "donchian_low":
        return sl.roll_prior(lo, n, np.min)
    if x == "volume_sma":
        return sl.sma(v, n)
    if x in ("ret", "btc_ret"):
        out = np.full(len(c), np.nan)
        out[n:] = (c[n:] / c[:-n] - 1) * 100
        return out
    if x == "funding":  # % paid by longs over the last n days at each bar close; unknown → NaN
        z = s.fund_raw()
        out = np.full(len(close_t), np.nan)
        if z is None:
            return out
        cs = np.concatenate([[0.0], np.cumsum(z[1])])
        a = np.searchsorted(z[0], close_t - n * DAY, side="right")
        bb = np.searchsorted(z[0], close_t, side="right")
        ok = (close_t - n * DAY >= z[0][0] - 9 * sl.H) & (close_t <= z[0][-1] + 9 * sl.H)
        out[ok] = (cs[bb] - cs[a])[ok] * 100
        return out
    raise RuleError(f"needs {x}")


def operand_values(op, s, btc, base_close_t, base_tf):
    """Operand aligned to the base bars: value of the last bar of its own timeframe closed by each base close."""
    if isinstance(op, float):
        return np.full(len(base_close_t), op)
    src = btc if op["x"].startswith("btc_") else s
    if src is None:
        return np.full(len(base_close_t), np.nan)
    tf = op.get("tf", base_tf)
    b = _bars(src, tf)
    key = ("op", op["x"], op.get("n"), op.get("k"), tf)
    if op["x"] == "funding":
        return _raw(b, "funding", op["n"], 0, s, base_close_t)
    vals = sl.cache(src, key, lambda: _raw(b, op["x"], op.get("n", 0), op.get("k", 0)))
    lag = op.get("lag", 0)
    if lag:
        vals = np.concatenate([np.full(lag, np.nan), vals[:-lag]]) if len(vals) > lag else np.full(len(vals), np.nan)
    if not len(b):
        return np.full(len(base_close_t), np.nan)
    ct = b[:, 0].astype(np.int64) + TF_MS[tf]
    j = np.searchsorted(ct, base_close_t, side="right") - 1
    return np.where(j >= 0, vals[np.maximum(j, 0)], np.nan)


def cond_mask(cs, s, btc, close_t, tf):
    m = np.ones(len(close_t), bool)
    for c in cs:
        a = operand_values(c["a"], s, btc, close_t, tf)
        b = operand_values(c["b"], s, btc, close_t, tf)
        with np.errstate(invalid="ignore"):
            if c["op"] == ">":
                m &= a > b
            elif c["op"] == "<":
                m &= a < b
            else:
                pa, pb = np.concatenate([[np.nan], a[:-1]]), np.concatenate([[np.nan], b[:-1]])
                m &= ((a > b) & (pa <= pb)) if c["op"] == "cross_above" else ((a < b) & (pa >= pb))
    return m


def signals(rule, s, btc=None):
    """[(signal time = bar close, side, bar index)] from path 1, in time order."""
    b = _bars(s, rule["tf"])
    if len(b) < 2:
        return []
    close_t = b[:, 0].astype(np.int64) + TF_MS[rule["tf"]]
    out = []
    lo = cond_mask(rule["long"], s, btc, close_t, rule["tf"]) if rule["long"] else np.zeros(len(b), bool)
    sh = cond_mask(rule["short"], s, btc, close_t, rule["tf"]) if rule["short"] else np.zeros(len(b), bool)
    for d in np.nonzero(lo ^ sh)[0]:
        out.append((int(close_t[d]), "LONG" if lo[d] else "SHORT", int(d)))
    return out


def gen(rule, btc=None):
    """Swing-lab signal generator for run_coin: entry at the next 4h open after the signal bar closes."""
    ex = rule["exit"]

    def g(s, p):
        b = _bars(s, rule["tf"])
        sig = signals(rule, s, btc)
        if not sig:
            return
        close_t = b[:, 0].astype(np.int64) + TF_MS[rule["tf"]]
        a = sl.cache(s, ("atr14", rule["tf"]), lambda: sl.atr(b, 14))
        exm = {side: cond_mask(ex[k], s, btc, close_t, rule["tf"]) for side, k in (("LONG", "exit_long"),
                                                                                   ("SHORT", "exit_short")) if ex.get(k)}
        stop_k, trail_k = p.get("stop_atr"), p.get("trail_atr")
        for t, side, d in sig:
            if not np.isfinite(a[d]):
                continue
            sg, c = (1 if side == "LONG" else -1), b[d, 4]
            nx = np.nonzero(exm[side][d + 1:])[0] if side in exm else []
            yield {"t": t, "side": side, "stop": float(c - sg * stop_k * a[d]) if stop_k else None,
                   "R": p.get("target_r") if stop_k else None, "trail": trail_k * a[d] if trail_k else None,
                   "exit_t": int(close_t[d + 1 + nx[0]]) if len(nx) else None,
                   "risk": float((stop_k or trail_k or 2) * a[d] / c),
                   "check": f"{p['name'][:60]}: {side.lower()} rule true at {rule['tf']} close ✓"}
    return g


# ---------------------------------------------------------------- path 2: pandas + plain loops (independent)
def _wilder2(vals, n):
    out, m = [float("nan")] * len(vals), None
    for i, v in enumerate(vals):
        if i == n - 1:
            m = sum(vals[:n]) / n
        elif i >= n:
            m = (m * (n - 1) + v) / n
        if m is not None:
            out[i] = m
    return pd.Series(out)


def _frame2(b):
    return pd.DataFrame(b[:, :6], columns=["t", "o", "h", "l", "c", "v"])


def _weekly2(b1):
    d = _frame2(b1)
    d["wk"] = pd.to_datetime(d.t, unit="ms").dt.to_period("W-SUN")
    g = d.groupby("wk")
    w = pd.DataFrame({"t": g.t.first(), "o": g.o.first(), "h": g.h.max(), "l": g.l.min(), "c": g.c.last(),
                      "v": g.v.sum(), "n": g.t.count(), "span": g.t.last() - g.t.first()})
    return w[(w.n == 7) & (w.span == 6 * DAY)].drop(columns=["n", "span"]).reset_index(drop=True)


def _raw2(d, x, n, k, s, close_t):
    c = d.c
    tr = pd.concat([d.h - d.l, (d.h - c.shift()).abs(), (d.l - c.shift()).abs()], axis=1).max(axis=1)
    tr.iloc[0] = d.h.iloc[0] - d.l.iloc[0] if len(d) else 0
    if x in ("close", "btc_close", "open", "high", "low", "volume"):
        return {"close": c, "btc_close": c, "open": d.o, "high": d.h, "low": d.l, "volume": d.v}[x]
    if x in ("ema", "btc_ema"):
        return c.ewm(span=n, adjust=False).mean().where(pd.Series(range(len(c))) >= n - 1)
    if x == "ema_ribbon":
        idx = pd.Series(range(len(c)), index=c.index)
        E = [c.ewm(span=n * i, adjust=False).mean().where(idx >= n * i - 1) for i in range(1, RIBBON + 1)]
        up = sum((E[i] > E[j]).astype(float) for i in range(RIBBON) for j in range(i + 1, RIBBON))
        return (up / (RIBBON * (RIBBON - 1) / 2) * 100).where(E[-1].notna())
    if x in ("sma", "btc_sma", "bb_mid", "volume_sma"):
        return (d.v if x == "volume_sma" else c).rolling(n).mean()
    if x == "rsi":
        dl = c.diff().fillna(0)
        g, lo = _wilder2(dl.clip(lower=0).tolist(), n), _wilder2((-dl).clip(lower=0).tolist(), n)
        return 100 - 100 / (1 + g / lo.where(lo != 0, 1e-12))
    if x in ("atr", "atr_pct"):
        a = _wilder2(tr.tolist(), n)
        return a if x == "atr" else a / c * 100
    if x == "adx":
        up, dn = d.h.diff().fillna(0), -d.l.diff().fillna(0)
        pdm = up.where((up > dn) & (up > 0), 0.0)
        mdm = dn.where((dn > up) & (dn > 0), 0.0)
        a = _wilder2(tr.tolist(), n)
        pdi, mdi = 100 * _wilder2(pdm.tolist(), n) / a, 100 * _wilder2(mdm.tolist(), n) / a
        dx = (100 * (pdi - mdi).abs() / (pdi + mdi).clip(lower=1e-12)).fillna(0)
        return _wilder2(dx.tolist(), n)
    if x.startswith("macd"):
        e12 = c.ewm(span=12, adjust=False).mean().where(pd.Series(range(len(c))) >= 11)
        e26 = c.ewm(span=26, adjust=False).mean().where(pd.Series(range(len(c))) >= 25)
        m = e12 - e26
        sig = m.fillna(0).ewm(span=9, adjust=False).mean().where(pd.Series(range(len(c))) >= 8)
        return {"macd": m, "macd_signal": sig, "macd_hist": m - sig}[x]
    if x in ("bb_upper", "bb_lower"):
        return c.rolling(n).mean() + (k if x == "bb_upper" else -k) * c.rolling(n).std(ddof=0)
    if x == "donchian_high":
        return d.h.shift(1).rolling(n).max()
    if x == "donchian_low":
        return d.l.shift(1).rolling(n).min()
    if x in ("ret", "btc_ret"):
        return (c / c.shift(n) - 1) * 100
    if x == "funding":
        z = s.fund_raw()
        if z is None:
            return pd.Series([np.nan] * len(close_t))
        ft, fr = pd.Series(z[0]), pd.Series(z[1])
        out = []
        for t in close_t:
            if t - n * DAY < z[0][0] - 9 * sl.H or t > z[0][-1] + 9 * sl.H:
                out.append(np.nan)
            else:
                out.append(float(fr[(ft > t - n * DAY) & (ft <= t)].sum()) * 100)
        return pd.Series(out)
    raise RuleError(f"needs {x}")


def signals2(rule, s, btc=None):
    """Same contract as signals(), recomputed with pandas indicators and a plain per-bar loop."""
    tf = rule["tf"]
    base = _frame2(s.b4 if tf == "4h" else s.b1)
    if len(base) < 2:
        return []
    close_t = (base.t.astype(np.int64) + TF_MS[tf]).tolist()
    memo = {}

    def vals(op):
        if isinstance(op, float):
            return [op] * len(close_t)
        k = (op["x"], op.get("n"), op.get("k"), op.get("tf", tf), op.get("lag", 0))
        if k in memo:
            return memo[k]
        src = btc if op["x"].startswith("btc_") else s
        if src is None:
            memo[k] = [np.nan] * len(close_t)
            return memo[k]
        otf = op.get("tf", tf)
        d = _weekly2(src.b1) if otf == "1w" else _frame2(src.b4 if otf == "4h" else src.b1)
        if op["x"] == "funding":
            memo[k] = _raw2(d, "funding", op["n"], 0, s, close_t).tolist()
            return memo[k]
        v = _raw2(d, op["x"], op.get("n", 0), op.get("k", 0), src, None).shift(op.get("lag", 0)).tolist()
        cts = (d.t.astype(np.int64) + TF_MS[otf]).tolist()
        out, j = [], -1
        for t in close_t:
            while j + 1 < len(cts) and cts[j + 1] <= t:
                j += 1
            out.append(v[j] if j >= 0 else np.nan)
        memo[k] = out
        return out

    def holds(cs, i):
        for c in cs:
            a, b = vals(c["a"]), vals(c["b"])
            if not (np.isfinite(a[i]) and np.isfinite(b[i])):
                return False
            if c["op"] == ">" and not a[i] > b[i]:
                return False
            if c["op"] == "<" and not a[i] < b[i]:
                return False
            if c["op"] in ("cross_above", "cross_below"):
                if i == 0 or not (np.isfinite(a[i - 1]) and np.isfinite(b[i - 1])):
                    return False
                up = a[i] > b[i] and a[i - 1] <= b[i - 1]
                dn = a[i] < b[i] and a[i - 1] >= b[i - 1]
                if not (up if c["op"] == "cross_above" else dn):
                    return False
        return True
    out = []
    for i in range(len(close_t)):
        lo = bool(rule["long"]) and holds(rule["long"], i)
        sh = bool(rule["short"]) and holds(rule["short"], i)
        if lo != sh:
            out.append((int(close_t[i]), "LONG" if lo else "SHORT", i))
    return out


def describe(rule):
    """Plain-language one-liner of a rule definition (for cards and Telegram)."""
    def op(o):
        if isinstance(o, float):
            return f"{o:g}"
        bits = [o["x"]] + ([str(o["n"])] if "n" in o else []) + ([f"{o['k']:g}σ"] if "k" in o else [])
        return " ".join(bits) + (f" ({o['tf']})" if o.get("tf") else "") + (f" {o['lag']} bars ago" if o.get("lag") else "")

    def cs(x):
        return " and ".join(f"{op(c['a'])} {c['op'].replace('_', ' ')} {op(c['b'])}" for c in x)
    ex = rule["exit"]
    parts = [f"{rule['tf']} bars"]
    if rule["long"]:
        parts.append(f"long when {cs(rule['long'])}")
    if rule["short"]:
        parts.append(f"short when {cs(rule['short'])}")
    e = [f"max hold {ex['hold_days']}d"] + [f"{k.replace('_', ' ')} {ex[k]:g}" for k in EXIT_NUM if k in ex]
    e += [f"exit {k[5:]} when {cs(ex[k])}" for k in ("exit_long", "exit_short") if ex.get(k)]
    return "; ".join(parts) + "; " + ", ".join(e)
