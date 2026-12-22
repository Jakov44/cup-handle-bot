"""Market regime from SPY (spec section 2) and universe breadth."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import SCAN, ScanParams
from .indicators import sma

RISK_ON, CAUTION, RISK_OFF = "risk-on", "caution", "risk-off"


def regime_series(spy: pd.DataFrame, p: ScanParams = SCAN) -> pd.DataFrame:
    """Regime on every bar of `spy` (NaN-free rows only). Each row applies to the next session."""
    c = spy["Close"].to_numpy(float)
    fast, slow = sma(c, p.regime_fast), sma(c, p.regime_slow)
    state = np.where(c < slow, RISK_OFF,
                     np.where((c > fast) & (fast > slow), RISK_ON, CAUTION))
    df = pd.DataFrame({"state": state, "close": c, "sma50": fast, "sma200": slow}, index=spy.index)
    return df[~np.isnan(slow)]


def regime(spy: pd.DataFrame, p: ScanParams = SCAN) -> dict:
    """Regime on the last bar of `spy`. Applies to orders for the next session.

    risk-off: close below the 200 DMA; risk-on: close above both and 50 > 200;
    caution: everything else (between the averages, or 50 DMA still below 200 DMA).
    """
    rs = regime_series(spy.iloc[-(p.regime_slow + 5):], p)
    if rs.empty or rs.index[-1] != spy.index[-1]:
        raise ValueError("not enough SPY history for the regime filter")
    last = rs.iloc[-1]
    return {"state": str(last["state"]), "date": str(rs.index[-1].date()),
            "close": float(last["close"]), "sma50": float(last["sma50"]),
            "sma200": float(last["sma200"])}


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
