"""Runs inside the sandbox as nobody with /opt/ft/bin/python. Freqtrade's own Backtesting engine, unchanged;
patches: exchange markets come from /data/ft/markets.json (the sandbox has no network), and a candle-derived
price tick of 0 falls back to the exchange tick (otherwise ccxt aborts on tiny-price coins).
argv: strategy_file class_name timeframe timerange pair,pair,... [datadir] [mode] [config-override JSON]"""
import copy
import glob
import json
import os
import shutil
import sys
import zipfile

src, cls, tf, timerange, pairs = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5].split(",")
DATA = sys.argv[6] if len(sys.argv) > 6 else "/data/ft/binance"
MODE = sys.argv[7] if len(sys.argv) > 7 else "spot"  # "futures" for strategies with can_short = True
ud = os.path.abspath("user_data")
os.makedirs(os.path.join(ud, "strategies"), exist_ok=True)
for f in glob.glob(os.path.join(os.path.dirname(src), "*.py")):  # sibling helper modules, unchanged
    shutil.copy(f, os.path.join(ud, "strategies"))

MK = json.load(open("/data/ft/markets.json"))
base = MK["BTC/USDT"]
for p in pairs:
    if p not in MK:  # delisted pair / perp: BTC/USDT rules with its own symbol (linear USDT perp in futures mode)
        m = copy.deepcopy(base)
        b = p.split("/")[0]
        m.update(symbol=p, id=b + "USDT", base=b, baseId=b, active=True)
        if MODE == "futures":
            m.update(type="swap", spot=False, margin=False, swap=True, future=False, option=False, contract=True,
                     linear=True, inverse=False, settle="USDT", settleId="USDT", contractSize=1.0, expiry=None)
        MK[p] = m
    MK[p]["active"] = True  # delisted since: freqtrade would silently drop inactive markets (survivorship bias)

for m in MK.values():  # backtest needs positive precisions; some saved markets carry 0 / None
    pr = m.setdefault("precision", {})
    for k in ("price", "amount", "cost", "base", "quote"):
        if not isinstance(pr.get(k), (int, float)) or pr.get(k) <= 0:
            pr[k] = 1e-8
import math  # noqa: E402

import ccxt  # noqa: E402

if ccxt.binance().precisionMode == ccxt.DECIMAL_PLACES:  # older ccxt (e.g. 2024.1 engine): saved tick sizes -> digits
    for m in MK.values():
        pr = m["precision"]
        for k in ("price", "amount", "cost", "base", "quote"):
            if pr[k] < 1:
                pr[k] = int(round(-math.log10(pr[k])))
from freqtrade.exchange import exchange as ex  # noqa: E402


def _markets(self, *a, **k):
    self._markets = MK
    self._last_markets_refresh = 10 ** 12
    return MK


ex.Exchange._load_async_markets = _markets
ex.Exchange.reload_markets = _markets
ex.Exchange._api_reload_markets = _markets
if hasattr(ex.Exchange, "_load_markets"):  # older releases (e.g. 2024.1) load markets through this method
    ex.Exchange._load_markets = _markets
ex.Exchange.validate_timeframes = lambda self, tf: None
ex.Exchange.additional_exchange_init = lambda self: None

if MODE == "futures" and hasattr(ex.Exchange, "fill_leverage_tiers"):
    _fill = ex.Exchange.fill_leverage_tiers

    def _fill_all(self):  # perps missing from freqtrade's bundled tier file (delisted): BTC's tiers; we run 1x anyway
        _fill(self)
        dflt = self._leverage_tiers.get("BTC/USDT:USDT") or [
            {"minNotional": 0.0, "maxNotional": 1e12, "maintenanceMarginRate": 0.01, "maxLeverage": 20.0, "maintAmt": 0.0}]
        for p in pairs:
            self._leverage_tiers.setdefault(p, copy.deepcopy(dflt))

    ex.Exchange.fill_leverage_tiers = _fill_all
from freqtrade.optimize import backtesting as bt  # noqa: E402

if hasattr(bt, "migrate_data"):  # 2025.x rewrites 8h funding files in place; /data is read-only and has 1h too
    bt.migrate_data = lambda *a, **k: None
_prec = getattr(bt.Backtesting, "get_pair_precision", None)  # absent in older freqtrade releases


def _safe_prec(self, pair, current_time):  # candle-derived tick size can come out 0 on tiny prices -> exchange tick
    p, mode = _prec(self, pair, current_time)
    return (p, mode) if p is None or p > 0 else (self.exchange.get_precision_price(pair), self.precision_mode_price)


if _prec:
    bt.Backtesting.get_pair_precision = _safe_prec
cfg = {"max_open_trades": -1, "margin_mode": "isolated" if MODE == "futures" else "", "stake_currency": "USDT", "stake_amount": 10, "tradable_balance_ratio": 1.0,
       "dry_run": True, "dry_run_wallet": 10 ** 9, "timeframe": tf, "fee": 0.001, "trading_mode": MODE,
       "exchange": {"name": "binance", "key": "", "secret": "", "pair_whitelist": pairs, "pair_blacklist": [],
                    "skip_pair_validation": True},
       "pairlists": [{"method": "StaticPairList"}],
       # order-book pricing only satisfies config validation (binance futures tickers carry no price); unused in backtests
       "entry_pricing": {"price_side": "same", "use_order_book": MODE == "futures", "order_book_top": 1},
       "exit_pricing": {"price_side": "same", "use_order_book": MODE == "futures", "order_book_top": 1}, "datadir": DATA, "user_data_dir": ud,
       "dataformat_ohlcv": "feather", "internals": {}}
OVR = json.loads(sys.argv[8]) if len(sys.argv) > 8 else {}  # 13c config-only variants: stoploss, max_entry_position_adjustment
assert set(OVR) <= {"stoploss", "max_entry_position_adjustment"}, OVR
cfg.update(OVR)
json.dump(cfg, open("config.json", "w"))
from freqtrade.main import main  # noqa: E402

try:
    main(["backtesting", "--config", "config.json", "--strategy", cls, "--strategy-path", os.path.join(ud, "strategies"),
          "--timerange", timerange, "--export", "trades", "--cache", "none", "--datadir", DATA,
          "--userdir", ud, "--timeframe", tf])
except SystemExit as e:
    if e.code not in (0, None):
        raise
trades = []
blobs = []
for z in glob.glob(os.path.join(ud, "backtest_results", "*.zip")):
    with zipfile.ZipFile(z) as f:
        blobs += [f.read(n) for n in f.namelist() if n.endswith(".json") and "_config" not in n and "meta" not in n]
for j in glob.glob(os.path.join(ud, "backtest_results", "*.json")):  # older releases export plain json
    if not j.endswith((".meta.json", ".last_result.json")) and "_config" not in j:
        blobs.append(open(j, "rb").read())
if not blobs:  # the engine stopped before writing a result (e.g. configuration error): not a "0 trades" result
    sys.exit("NO BACKTEST RESULT")
for b in blobs:
    d = json.loads(b)
    for s in (d.get("strategy") or {}).values():
        trades += s.get("trades", [])
json.dump(trades, open("trades.json", "w"))
print("TRADES", len(trades))
