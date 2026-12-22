"""Initial stop (spec section 6) and position size (spec section 7)."""
from __future__ import annotations

import math

from .config import RISK, RiskParams


def initial_stop(entry: float, handle_low: float, atr14: float, p: RiskParams = RISK) -> float:
    stop = max(handle_low - p.stop_atr_mult * atr14, entry * (1 - p.max_stop_dist))
    if (entry - stop) / entry < p.min_stop_dist:
        stop = entry * (1 - p.min_stop_dist)
    return stop


def position_size(equity: float, risk_frac: float, entry: float, stop: float,
                  avg_volume: float, p: RiskParams = RISK) -> dict:
    per_share = entry - stop
    by_risk = math.floor(equity * risk_frac / per_share) if per_share > 0 else 0
    by_value = math.floor(equity * p.max_position_frac / entry)
    by_volume = math.floor(avg_volume * p.max_adv_frac)
    shares = max(0, min(by_risk, by_value, by_volume))
    limit = {by_risk: "risk", by_value: "20% of capital", by_volume: "1% of volume"}[shares] if shares else None
    return {"shares": shares, "value": shares * entry, "risk": shares * per_share,
            "risk_frac": shares * per_share / equity if equity else 0.0, "limited_by": limit}
