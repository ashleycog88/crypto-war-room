"""Isolated-margin liquidation math shared by the lab engine (swing_lab.py) and the live trade tickets (ticket.py)."""


def liq_dist(side, lev, mmr, cum_over_n=0.0):
    """Isolated linear perp liquidation distance from entry (fraction): long LP = E(1−1/L−cum/N)/(1−mmr),
    short LP = E(1+1/L+cum/N)/(1+mmr)."""
    if side == "LONG":
        return 1 - (1 - 1 / lev - cum_over_n) / (1 - mmr)
    return (1 + 1 / lev + cum_over_n) / (1 + mmr) - 1


def tier_row(tiers, notional):
    """Binance maintenance tier (lo, hi, mmr, cum, max_lev) for a position's notional."""
    return next((tuple(x) for x in tiers if x[0] <= notional < x[1]), tuple(tiers[-1]))
