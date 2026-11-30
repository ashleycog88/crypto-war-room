"""Phase 9 indicator factory: point-in-time features at each daily close (UTC), from 4h / 1d / 1w candles closed by then,
plus futures metrics (same-day close), funding, on-chain / sentiment (next day, REQ-905). Missing stays missing (REQ-912).
DEFS (name → plain definition) is the report appendix."""
import numpy as np
import pandas as pd

DAY, H4 = 86_400_000, 14_400_000
DEFS = {}


def _d(name, text):
    DEFS[name] = text
    return name


def sma(x, n):
    return x.rolling(n, min_periods=n).mean()


def ema(x, n):
    return x.ewm(span=n, adjust=False, min_periods=n).mean()


def wilder(x, n):
    return x.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def rsi(c, n):
    d = c.diff()
    up, dn = wilder(d.clip(lower=0), n), wilder((-d).clip(lower=0), n)
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def atr(b, n):
    pc = b.c.shift()
    tr = pd.concat([b.h - b.l, (b.h - pc).abs(), (b.l - pc).abs()], axis=1).max(axis=1)
    return wilder(tr, n)


def price_block(b, p):
    """Trend / momentum / volatility / volume features on one bar frame (columns o h l c v); p = name prefix."""
    c, h, lo, v = b.c, b.h, b.l, b.v
    F = {}
    lens = {"d": (5, 10, 20, 50, 100, 200), "w": (4, 10, 20, 50), "h": (20, 50, 120)}[p]
    for n in lens:
        F[_d(f"{p}_sma{n}", f"close / SMA({n}) − 1 on {p} bars")] = c / sma(c, n) - 1
    for n in {"d": (9, 21, 55, 100, 200), "w": (13, 26), "h": (9, 21)}[p]:
        F[_d(f"{p}_ema{n}", f"close / EMA({n}) − 1 on {p} bars")] = c / ema(c, n) - 1
    for n in {"d": (1, 3, 7, 14, 30, 60, 90, 180, 365), "w": (4, 13, 26, 52), "h": (1, 6, 18, 42)}[p]:
        F[_d(f"{p}_roc{n}", f"% change over {n} {p} bars")] = c / c.shift(n) - 1
    for n in {"d": (2, 7, 14, 21), "w": (14,), "h": (14,)}[p]:
        F[_d(f"{p}_rsi{n}", f"RSI({n}) Wilder on {p} bars")] = rsi(c, n)
    m = ema(c, 12) - ema(c, 26)
    F[_d(f"{p}_macdh", f"MACD(12,26,9) histogram / close on {p} bars")] = (m - ema(m, 9)) / c
    a14 = atr(b, 14)
    F[_d(f"{p}_atr14", f"ATR(14) / close on {p} bars")] = a14 / c
    sd20 = c.rolling(20, min_periods=20).std(ddof=0)
    F[_d(f"{p}_bbb", f"Bollinger(20,2) %b on {p} bars")] = (c - (sma(c, 20) - 2 * sd20)) / (4 * sd20)
    F[_d(f"{p}_vz20", f"volume z-score over 20 {p} bars")] = (v - sma(v, 20)) / v.rolling(20, min_periods=20).std()
    for n in {"d": (20, 55, 100), "w": (20,), "h": (20,)}[p]:
        hi, lw = h.shift(1).rolling(n, min_periods=n).max(), lo.shift(1).rolling(n, min_periods=n).min()
        F[_d(f"{p}_don{n}", f"Donchian({n}) position: (close − prior low) / (prior high − prior low), {p}")] = (c - lw) / (hi - lw)
    r1 = np.log(c).diff()
    for n in {"d": (7, 30, 90), "w": (13,), "h": (42,)}[p]:
        F[_d(f"{p}_rv{n}", f"realized volatility (std of log returns) over {n} {p} bars")] = r1.rolling(n, min_periods=n).std()
    if p != "d":
        return F
    F[_d("d_sma20_50", "SMA(20) / SMA(50) − 1")] = sma(c, 20) / sma(c, 50) - 1
    F[_d("d_sma50_200", "SMA(50) / SMA(200) − 1 (golden/death cross distance)")] = sma(c, 50) / sma(c, 200) - 1
    F[_d("d_macdh_fast", "MACD(5,35,5) histogram / close")] = ((ema(c, 5) - ema(c, 35)) - ema(ema(c, 5) - ema(c, 35), 5)) / c
    up, dn = h.diff(), -lo.diff()
    pdm = up.where((up > dn) & (up > 0), 0.0)
    mdm = dn.where((dn > up) & (dn > 0), 0.0)
    pdi, mdi = 100 * wilder(pdm, 14) / a14, 100 * wilder(mdm, 14) / a14
    F[_d("d_adx14", "ADX(14)")] = wilder(100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan), 14)
    F[_d("d_di14", "+DI(14) − −DI(14)")] = pdi - mdi
    au = h.rolling(26, min_periods=26).apply(lambda x: x.argmax(), raw=True) / 25 * 100
    ad = lo.rolling(26, min_periods=26).apply(lambda x: x.argmin(), raw=True) / 25 * 100
    F[_d("d_aroon_up", "Aroon up(25)")], F[_d("d_aroon_dn", "Aroon down(25)")] = au, ad
    F[_d("d_aroon_osc", "Aroon oscillator(25)")] = au - ad
    ten = (h.rolling(9).max() + lo.rolling(9).min()) / 2
    kij = (h.rolling(26).max() + lo.rolling(26).min()) / 2
    sa, sb = ((ten + kij) / 2).shift(26), ((h.rolling(52).max() + lo.rolling(52).min()) / 2).shift(26)
    F[_d("d_ichi_cloud", "Ichimoku: close / top of cloud − 1")] = c / pd.concat([sa, sb], axis=1).max(axis=1) - 1
    F[_d("d_ichi_cloud_lo", "Ichimoku: close / bottom of cloud − 1")] = c / pd.concat([sa, sb], axis=1).min(axis=1) - 1
    F[_d("d_ichi_tk", "Ichimoku: Tenkan / Kijun − 1")] = ten / kij - 1
    F[_d("d_supertrend", "Supertrend(10,3) direction: +1 above, −1 below")] = _supertrend(b, 10, 3)
    F[_d("d_psar", "Parabolic SAR(0.02,0.2): (close − SAR) / close")] = (c - _psar(b)) / c
    ll, hh = lo.rolling(14, min_periods=14).min(), h.rolling(14, min_periods=14).max()
    k = 100 * (c - ll) / (hh - ll)
    F[_d("d_stoch_k", "Stochastic %K(14)")], F[_d("d_stoch_d", "Stochastic %D(14,3)")] = k, sma(k, 3)
    F[_d("d_willr", "Williams %R(14)")] = -100 * (hh - c) / (hh - ll)
    tp = (h + lo + c) / 3
    F[_d("d_cci20", "CCI(20)")] = (tp - sma(tp, 20)) / (0.015 * tp.rolling(20).apply(lambda x: np.mean(np.abs(x - x.mean())), raw=True))
    dc = c.diff()
    F[_d("d_tsi", "TSI(25,13)")] = 100 * ema(ema(dc, 25), 13) / ema(ema(dc.abs(), 25), 13)
    mf = tp * v
    pos = mf.where(tp > tp.shift(), 0.0).rolling(14).sum()
    neg = mf.where(tp < tp.shift(), 0.0).rolling(14).sum()
    F[_d("d_mfi14", "Money Flow Index(14)")] = 100 - 100 / (1 + pos / neg.replace(0, np.nan))
    for n in (7, 30):
        F[_d(f"d_atr{n}", f"ATR({n}) / close")] = atr(b, n) / c
    F[_d("d_bbw", "Bollinger(20,2) width / SMA(20)")] = 4 * sd20 / sma(c, 20)
    kc = atr(b, 10)
    F[_d("d_kelt", "Keltner(20, 2×ATR10) position")] = (c - (ema(c, 20) - 2 * kc)) / (4 * kc)
    lhl, lco = np.log(h / lo), np.log(c / b.o)
    F[_d("d_gk30", "Garman-Klass volatility, 30 days")] = np.sqrt((0.5 * lhl ** 2 - (2 * np.log(2) - 1) * lco ** 2).rolling(30).mean())
    F[_d("d_park30", "Parkinson volatility, 30 days")] = np.sqrt((lhl ** 2 / (4 * np.log(2))).rolling(30).mean())
    F[_d("d_rv7_90", "realized vol 7d / 90d")] = r1.rolling(7).std() / r1.rolling(90).std()
    F[_d("d_skew30", "skew of daily log returns, 30 days")] = r1.rolling(30).skew()
    F[_d("d_kurt30", "kurtosis of daily log returns, 30 days")] = r1.rolling(30).kurt()
    F[_d("d_dd90", "close / 90-day high − 1")] = c / h.rolling(90, min_periods=90).max() - 1
    F[_d("d_hi365", "close / 365-day high − 1")] = c / h.rolling(365, min_periods=365).max() - 1
    F[_d("d_lo365", "close / 365-day low − 1")] = c / lo.rolling(365, min_periods=365).min() - 1
    for n in (20, 60):
        F[_d(f"d_z{n}", f"z-score of close over {n} days")] = (c - sma(c, n)) / c.rolling(n).std()
    obv = (np.sign(dc).fillna(0) * v).cumsum()
    F[_d("d_obv20", "OBV 20-day slope / 20-day volume")] = (obv - obv.shift(20)) / v.rolling(20).sum()
    mfm = ((c - lo) - (h - c)) / (h - lo).replace(0, np.nan)
    F[_d("d_cmf20", "Chaikin Money Flow(20)")] = (mfm * v).rolling(20).sum() / v.rolling(20).sum()
    F[_d("d_vz60", "volume z-score over 60 days")] = (v - sma(v, 60)) / v.rolling(60).std()
    F[_d("d_vwap20", "close / 20-day VWAP − 1")] = c / ((tp * v).rolling(20).sum() / v.rolling(20).sum()) - 1
    F[_d("d_dvol", "log10 daily dollar volume")] = np.log10(v.clip(lower=1))
    F[_d("d_v7_30", "7-day / 30-day average volume")] = sma(v, 7) / sma(v, 30)
    F[_d("d_pi_gap", "Pi-cycle gap: SMA(111) / (2 × SMA(350)) − 1")] = sma(c, 111) / (2 * sma(c, 350)) - 1
    F[_d("d_sma1400", "close / 200-week (1400-day) MA − 1")] = c / sma(c, 1400) - 1
    return F


def _supertrend(b, n, k):
    a = atr(b, n).to_numpy()
    hl2 = ((b.h + b.l) / 2).to_numpy()
    c = b.c.to_numpy()
    out = np.full(len(c), np.nan)
    up = dn = np.nan
    d = 1
    for i in range(len(c)):
        if not np.isfinite(a[i]):
            continue
        bu, bd = hl2[i] + k * a[i], hl2[i] - k * a[i]
        up = bu if not np.isfinite(up) or bu < up or c[i - 1] > up else up
        dn = bd if not np.isfinite(dn) or bd > dn or c[i - 1] < dn else dn
        d = 1 if c[i] > up else (-1 if c[i] < dn else d)
        out[i] = d
    return pd.Series(out, index=b.index)


def _psar(b, af0=0.02, mx=0.2):
    h, lo = b.h.to_numpy(), b.l.to_numpy()
    out = np.full(len(h), np.nan)
    if len(h) < 3:
        return pd.Series(out, index=b.index)
    up, sar, ep, af = True, lo[0], h[0], af0
    for i in range(1, len(h)):
        sar = sar + af * (ep - sar)
        if up:
            sar = min(sar, lo[i - 1], lo[i - 2] if i > 1 else lo[i - 1])
            if lo[i] < sar:
                up, sar, ep, af = False, ep, lo[i], af0
            elif h[i] > ep:
                ep, af = h[i], min(mx, af + af0)
        else:
            sar = max(sar, h[i - 1], h[i - 2] if i > 1 else h[i - 1])
            if h[i] > sar:
                up, sar, ep, af = True, ep, h[i], af0
            elif lo[i] < ep:
                ep, af = lo[i], min(mx, af + af0)
        out[i] = sar
    return pd.Series(out, index=b.index)


def frame(arr):
    return pd.DataFrame(np.asarray(arr, float)[:, :6], columns=["t", "o", "h", "l", "c", "v"])


def weekly(d1):
    """Complete Monday–Sunday weeks from daily bars; t = week open."""
    w = d1.assign(wk=((d1.t // DAY).astype(np.int64) + 3) // 7)
    g = w.groupby("wk")
    out = pd.DataFrame({"t": g.t.first(), "o": g.o.first(), "h": g.h.max(), "l": g.l.min(), "c": g.c.last(), "v": g.v.sum(),
                        "n": g.t.count()})
    return out[out.n == 7].drop(columns="n").reset_index(drop=True)


def asof(days_close, src_close, vals):
    """Value of the last source row whose availability time ≤ each daily close (NaN before)."""
    if len(src_close) == 0:
        return np.full(len(days_close), np.nan)
    j = np.searchsorted(np.asarray(src_close, np.int64), np.asarray(days_close, np.int64), side="right") - 1
    v = np.asarray(vals, float)
    return np.where(j >= 0, v[np.maximum(j, 0)], np.nan)


def coin_features(d1, b4=None, funding=None, metrics=None, onchain=None, market=None):
    """All features for one coin at each daily close. d1/b4: [t,o,h,l,c,v] arrays; funding: (times, rates);
    metrics / onchain / market: DataFrames with column 'avail' (first usable daily close) and value columns."""
    D = frame(d1)
    close_t = D.t.to_numpy(np.int64) + DAY
    out = pd.DataFrame({"t": D.t.astype(np.int64), "close": D.c})
    for k, v in price_block(D, "d").items():
        out[k] = v.to_numpy()
    W = weekly(D)
    for k, v in price_block(W, "w").items():
        out[k] = asof(close_t, W.t.to_numpy(np.int64) + 7 * DAY, v.to_numpy()) if len(W) else np.nan
    if b4 is not None and len(b4):
        B = frame(b4)
        for k, v in price_block(B, "h").items():
            out[k] = asof(close_t, B.t.to_numpy(np.int64) + H4, v.to_numpy())
    else:
        for k in [n for n in DEFS if n.startswith("h_")]:
            out[k] = np.nan
    for n in (1, 3, 7, 30):
        name = _d(f"fund{n}", f"sum of funding rates paid by longs over the last {n} days (%)")
        out[name] = np.nan
        if funding is not None and len(funding[0]):
            ft, fr = np.asarray(funding[0], np.int64), np.asarray(funding[1], float)
            cs = np.concatenate([[0.0], np.cumsum(fr)])
            a, b = np.searchsorted(ft, close_t - n * DAY, side="right"), np.searchsorted(ft, close_t, side="right")
            ok = (close_t - n * DAY >= ft[0]) & (close_t <= ft[-1] + DAY)
            out.loc[ok, name] = ((cs[b] - cs[a]) * 100)[ok]
    out[_d("fund_z30", "funding(1d) z-score vs its last 30 days")] = (out.fund1 - out.fund1.rolling(30, min_periods=20).mean()) / out.fund1.rolling(30, min_periods=20).std()
    _ext(out, close_t, metrics, {
        "oi_usd": None, "top_ls_acc": "top-trader long/short account ratio (daily mean)",
        "top_ls_pos": "top-trader long/short position ratio (daily mean)", "ls_acc": "all-account long/short ratio (daily mean)",
        "taker": "taker buy/sell volume ratio (daily mean)"}, "m_")
    if "m_oi_usd" in out:
        for n in (1, 7, 30):
            out[_d(f"m_oi_chg{n}", f"open interest (USD) change over {n} days")] = out.m_oi_usd / out.m_oi_usd.shift(n) - 1
        out[_d("m_oi_vol", "open interest (USD) / 30-day average dollar volume")] = out.m_oi_usd / sma(D.v, 30).to_numpy()
        out[_d("m_taker7", "7-day mean taker buy/sell ratio")] = out.m_taker.rolling(7, min_periods=5).mean()
        out[_d("m_ls_z30", "long/short account ratio z-score over 30 days")] = (out.m_ls_acc - out.m_ls_acc.rolling(30, min_periods=20).mean()) / out.m_ls_acc.rolling(30, min_periods=20).std()
        out = out.drop(columns="m_oi_usd")
    for pre, src in (("oc_", onchain), ("mk_", market)):
        _onchain(out, close_t, src, pre)
    for k in DEFS:  # REQ-912: a feature this coin lacks is a missing column, never a filled one
        if k not in out:
            out[k] = np.nan
    return out


def _ext(out, close_t, df, cols, pre):
    for c, text in cols.items():
        name = pre + c
        if text:
            _d(name, text)
        out[name] = asof(close_t, df.avail.to_numpy(np.int64), df[c].to_numpy()) if df is not None and c in df else np.nan


def _onchain(out, close_t, df, pre):
    """On-chain + sentiment block. 'oc_' = the coin's own chain (BTC/ETH), 'mk_' = market context (BTC chain, F&G,
    stablecoins) shared by every coin. Values become usable at df.avail (next day's close)."""
    who = "own chain" if pre == "oc_" else "market (BTC chain / sentiment)"
    have = df is not None and len(df)
    g = (lambda c: asof(close_t, df.avail.to_numpy(np.int64), df[c].to_numpy()) if have and c in df else np.full(len(close_t), np.nan))
    s = lambda x: pd.Series(x)
    mv = s(g("CapMVRVCur"))
    out[_d(pre + "mvrv", f"MVRV ratio, {who}")] = mv
    out[_d(pre + "mvrv_z", f"MVRV z-score over 365 days, {who}")] = (mv - mv.rolling(365, min_periods=200).mean()) / mv.rolling(365, min_periods=200).std()
    aa = s(g("AdrActCnt"))
    for n in (7, 30):
        out[_d(pre + f"aa{n}", f"active-address growth over {n} days (7-day means), {who}")] = aa.rolling(7).mean() / aa.rolling(7).mean().shift(n) - 1
    hr = s(g("HashRate"))
    out[_d(pre + "hash_ribbon", f"hash-rate ribbon SMA30/SMA60 − 1, {who}")] = sma(hr, 30) / sma(hr, 60) - 1
    out[_d(pre + "hash30", f"hash-rate growth over 30 days, {who}")] = sma(hr, 7) / sma(hr, 7).shift(30) - 1
    tx = s(g("TxCnt"))
    out[_d(pre + "tx30", f"transaction-count growth over 30 days, {who}")] = sma(tx, 7) / sma(tx, 7).shift(30) - 1
    nvt = s(g("CapMrktCurUSD")) / sma(tx, 28)
    out[_d(pre + "nvt_z", f"NVT proxy (market cap / 28-day tx count) z-score over 365 days, {who}")] = (nvt - nvt.rolling(365, min_periods=200).mean()) / nvt.rolling(365, min_periods=200).std()
    fee = s(g("FeeTotNtv"))
    out[_d(pre + "fee_z", f"fee z-score over 90 days, {who}")] = (fee - fee.rolling(90, min_periods=60).mean()) / fee.rolling(90, min_periods=60).std()
    out[_d(pre + "iss", f"daily issuance (USD) / market cap, {who}")] = s(g("IssTotUSD")) / s(g("CapMrktCurUSD"))
    sp = s(g("SplyCur"))
    out[_d(pre + "sply365", f"supply growth over 365 days, {who}")] = sp / sp.shift(365) - 1
    if pre == "mk_":
        f = s(g("fng"))
        out[_d("mk_fng", "Fear & Greed index")] = f
        out[_d("mk_fng7", "Fear & Greed 7-day mean")] = f.rolling(7).mean()
        out[_d("mk_fng_chg7", "Fear & Greed change over 7 days")] = f - f.shift(7)
        st = s(g("stable_usd"))
        for n in (7, 30, 90):
            out[_d(f"mk_stable{n}", f"stablecoin supply growth over {n} days")] = st / st.shift(n) - 1
        bc = s(g("btc_close"))
        for n in (7, 30, 90):
            out[_d(f"mk_btc_roc{n}", f"BTC % change over {n} days (market context)")] = bc / bc.shift(n) - 1
        out[_d("mk_btc_sma200", "BTC close / SMA(200) − 1 (market context)")] = bc / sma(bc, 200) - 1
        out[_d("mk_btc_rv30", "BTC 30-day realized volatility (market context)")] = np.log(bc).diff().rolling(30).std()


def relative(panel):
    """Cross-coin features computed from the same-date panel only (no time travel): coin vs BTC and ranks."""
    p = panel
    for n in (7, 30, 90):
        p[_d(f"x_rel{n}", f"coin % change minus BTC % change over {n} days")] = p[f"d_roc{n}"] - p[f"mk_btc_roc{n}"]
    p[_d("x_rank30", "cross-sectional rank (0–1) of 30-day % change among the panel's coins that day")] = \
        p.groupby("t")["d_roc30"].rank(pct=True)
    p[_d("x_rank_vol", "cross-sectional rank (0–1) of 30-day realized volatility that day")] = \
        p.groupby("t")["d_rv30"].rank(pct=True)
    p[_d("x_rank_dvol", "cross-sectional rank (0–1) of dollar volume that day")] = p.groupby("t")["d_dvol"].rank(pct=True)
    cal = pd.to_datetime(p.t, unit="ms")
    p[_d("cal_dow_sin", "day of week (sine)")] = np.sin(2 * np.pi * cal.dt.dayofweek / 7)
    p[_d("cal_month_sin", "month of year (sine)")] = np.sin(2 * np.pi * cal.dt.month / 12)
    halv = np.array(["2012-11-28", "2016-07-09", "2020-05-11", "2024-04-20"], dtype="datetime64[ms]").astype(np.int64)
    j = np.searchsorted(halv, p.t.to_numpy(np.int64), side="right") - 1
    p[_d("cal_halving", "days since the last Bitcoin halving / 1460")] = np.where(j >= 0, (p.t - halv[np.maximum(j, 0)]) / DAY / 1460, np.nan)
    return p


def feature_names():
    return [k for k in DEFS]
