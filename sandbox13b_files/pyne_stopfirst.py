"""Conservative stop-first broker for PyneCore (13c audit, item 4). Runs inside the sandbox.

PyneCore copies TradingView's intrabar path: open -> the nearer extreme -> the other -> close. With a bracket
(strategy.exit stop + limit) inside one bar that can fill the TARGET first. Stop-first: while a position is open,
the path visits the adverse extreme first (long: open -> low -> high -> close; short: open -> high -> low -> close),
so a bar holding both levels fills the stop. Gap-through-open fills stay PyneCore's at-open logic (fill at the
open), as in swing_lab.walk. Flat bars keep the TradingView path (entries only)."""
import inspect
import textwrap

OLD = "ohlc = self.h - self.o < self.o - self.l"
NEW = "ohlc = _p13_stop_first_path(self)"


def stop_first_path(pos):
    """True = open -> high first; False = open -> low first."""
    tv = pos.h - pos.o < pos.o - pos.l
    size = getattr(pos, "size", 0) or 0
    if size > 0:
        return False
    if size < 0:
        return True
    return tv


def apply(st=None):
    """Patch SimPosition.process_orders in place; raises if PyneCore's code differs from the audited 6.12.1 line."""
    if st is None:
        from pynecore.lib import strategy as st
    cls = st.SimPosition
    if getattr(cls, "_p13_stop_first", False):
        return cls
    src = textwrap.dedent(inspect.getsource(cls.process_orders))
    if src.count(OLD) != 1:
        raise RuntimeError("pyne_stopfirst: PyneCore's intrabar path line changed; refusing to run unpatched")
    g = st.__dict__
    g["_p13_stop_first_path"] = stop_first_path
    exec(compile(src.replace(OLD, NEW), inspect.getsourcefile(cls), "exec"), g)
    cls.process_orders = g.pop("process_orders")
    cls._p13_stop_first = True
    return cls
