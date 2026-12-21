"""Price-based universe filters from spec section 3, evaluated as of bar t (no look-ahead)."""
from __future__ import annotations

from .config import UNIVERSE, UniverseParams
from .detector import Bars


def passes_liquidity(bars: Bars, t: int, p: UniverseParams = UNIVERSE) -> bool:
    if t + 1 < p.min_history_bars:
        return False
    if bars.close[t] < p.min_price:
        return False
    s = max(0, t - p.dollar_volume_bars + 1)
    dollar_vol = (bars.close[s:t + 1] * bars.volume[s:t + 1]).mean()
    return dollar_vol >= p.min_dollar_volume
