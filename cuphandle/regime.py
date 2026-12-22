"""Market regime from SPY (spec section 2) and universe breadth."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import SCAN, ScanParams
from .indicators import sma

RISK_ON, CAUTION, RISK_OFF = "risk-on", "caution", "risk-off"


def regime(spy: pd.DataFrame, p: ScanParams = SCAN) -> dict:
    """Regime on the last bar of `spy`. Applies to orders for the next session."""
    c = spy["Close"].to_numpy(float)
    fast, slow = sma(c, p.regime_fast)[-1], sma(c, p.regime_slow)[-1]
    close = c[-1]
    if np.isnan(slow):
        raise ValueError("not enough SPY history for the regime filter")
    if close < slow:
        state = RISK_OFF
    elif close > fast and fast > slow:
        state = RISK_ON
    else:
        state = CAUTION      # between the averages, or 50 DMA still below 200 DMA
    return {"state": state, "date": str(spy.index[-1].date()), "close": float(close),
            "sma50": float(fast), "sma200": float(slow)}


def breadth(closes: dict[str, np.ndarray], n: int = 50) -> float | None:
    """Share of tickers whose last close is above their n-day average."""
    above = total = 0
    for c in closes.values():
        if len(c) >= n:
            total += 1
            above += c[-1] > c[-n:].mean()
    return above / total if total else None


def rs_percentiles(closes: dict[str, np.ndarray], lookback: int = 252) -> dict[str, float]:
    """12-month return, ranked as a 0-100 percentile across the universe."""
    rets = {t: c[-1] / c[-lookback - 1] - 1 for t, c in closes.items()
            if len(c) > lookback and c[-lookback - 1] > 0}
    if not rets:
        return {}
    s = pd.Series(rets)
    return (s.rank(pct=True) * 100).to_dict()
