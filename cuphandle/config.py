"""Strategy parameters, as given in "Cup & Handle bot - Specifikacija v1".

Every number here is a starting hypothesis that the backtest must confirm
(spec section 4: look for a stable plateau of results, not a single optimum).
Section numbers refer to the spec.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class DetectorParams:
    # --- Section 4: Cup & Handle definition ---
    prior_rise_min: float = 0.30        # >= 30% from lowest close ...
    prior_rise_lookback: int = 126      # ... in the ~126 bars before the left rim
    cup_min_bars: int = 35              # 7 weeks
    cup_max_bars: int = 325             # 65 weeks
    cup_depth_min: float = 0.12
    cup_depth_max: float = 0.35         # 12-33% typical, up to 35% allowed
    bottom_zone: tuple = (0.20, 0.80)   # bottom in the middle 60% of the cup
    u_band: float = 0.20                # "lower 20% of the depth" ...
    u_min_frac: float = 0.25            # ... must hold >= 25% of cup closes
    right_rim_min: float = 0.90         # handle top >= 90% of left rim
    right_rim_max: float = 1.05         # NOT in the spec: rims "near the same level" (Bulkowski);
                                        # without it, staircases with a much higher right side pass
    handle_min_bars: int = 5
    handle_max_bars: int = 20
    handle_depth_max: float = 0.12      # <= 12% from handle top
    handle_depth_vs_cup_max: float = 0.50  # and <= 50% of the cup depth
    handle_vol_ratio_max: float = 1.0   # avg handle volume < 50-day avg
    vol_avg_bars: int = 50
    pivot_tolerance: float = 0.01       # 1% tolerance for a right-rim plateau
    rim_peak_halfwidth: int = 5         # left rim must be a local high over +/- 5 bars


@dataclass(frozen=True)
class SignalParams:
    # --- Section 5: entry signal, evaluated on the close of day D ---
    breakout_margin: float = 1.001      # close > pivot * 1.001
    breakout_vol_ratio: float = 1.40    # volume >= 140% of prior 50-day avg
    close_in_range_min: float = 0.50    # close in upper half of the day's range
    trend_sma: int = 200                # section 3: close > 200 DMA
    entry_limit: float = 1.05           # D+1 limit = pivot * 1.05
    atr_period: int = 14


@dataclass(frozen=True)
class UniverseParams:
    # --- Section 3: universe and quality filters ---
    min_price: float = 10.0
    min_dollar_volume: float = 20e6     # 50-day average daily turnover
    dollar_volume_bars: int = 50
    min_history_bars: int = 378         # ~18 months
    # market cap >= 1B and RS >= 70 are applied by the scanner (phase F2)


DETECTOR = DetectorParams()
SIGNAL = SignalParams()
UNIVERSE = UniverseParams()
