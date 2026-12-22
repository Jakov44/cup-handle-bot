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


@dataclass(frozen=True)
class ScanParams:
    # --- Section 2: market regime (SPY daily close) ---
    regime_ticker: str = "SPY"
    regime_fast: int = 50
    regime_slow: int = 200
    breadth_min: float = 0.40           # "to test": reported, not yet a gate
    breadth_gate: bool = False
    # --- Section 3: remaining quality filters ---
    rs_lookback: int = 252              # 12-month return
    rs_min: float = 70                  # percentile within the universe
    min_market_cap: float = 1e9
    # --- Section 9: earnings ---
    earnings_block_days: int = 10       # no entry if earnings within the next 10 trading days
    # --- Data check (section 8 kill-switch) ---
    min_fresh_fraction: float = 0.95    # share of tickers that must have today's bar


@dataclass(frozen=True)
class RiskParams:
    # --- Section 7: position sizing ---
    capital: float = 30_000.0           # simulation account (USD)
    risk_on: float = 0.005              # 0.5% per trade
    risk_caution: float = 0.0025        # 0.25% in the caution regime
    max_position_frac: float = 0.20
    max_adv_frac: float = 0.01          # <= 1% of 20-day average volume
    adv_bars: int = 20
    # --- Section 6: initial stop ---
    stop_atr_mult: float = 0.25         # handle low - 0.25 x ATR(14)
    max_stop_dist: float = 0.08         # but never more than 8% below entry
    min_stop_dist: float = 0.035        # if closer than 3.5%, stop = entry x 0.965
    # --- Section 8: portfolio limits used by the scanner ---
    max_new_per_day: int = 2
    max_positions: int = 6
    caution_max_positions: int = 3


SCAN = ScanParams()
RISK = RiskParams()


@dataclass(frozen=True)
class SimParams:
    # --- Section 10: execution model ---
    slippage: float = 0.0015            # 0.15% against us on market fills (0.1-0.2% in the spec)
    commission_per_share: float = 0.005  # IBKR fixed pricing
    commission_min: float = 1.0
    commission_max_frac: float = 0.01   # at most 1% of trade value
    # --- Section 6: exits ---
    t1_fraction: float = 0.5            # sell 50% at T1
    t1_enabled: bool = True
    trail_after_r: float = 2.0          # trailing only once the trade made +2R
    trail_atr: float = 3.0              # highest close since entry - 3 x ATR(14)
    trail_atr_risk_off: float = 2.0     # tightened to 2 x ATR in risk-off
    time_stop_enabled: bool = True
    time_stop_bars: int = 20            # after 20 trading days ...
    time_stop_r: float = 0.5            # ... without reaching +0.5R: exit next open
    earnings_reduce: bool = True        # halve at the close of the day before earnings
    # --- Section 8: portfolio limits ---
    max_total_risk: float = 0.03        # sum of (entry - stop) x shares, as % of equity
    max_sector_positions: int = 2
    max_sector_frac: float = 0.30
    daily_loss_block: float = 0.02      # day loss > 2%: no new entries next day
    weekly_loss_block: float = 0.03     # week loss > 3%: no new entries until next week
    drawdown_reduce: float = 0.08       # drawdown >= 8%: risk per trade drops to 0.25%
    drawdown_halt: float = 0.12         # drawdown >= 12%: no new entries, manual review
    reduced_risk: float = 0.0025
    max_consecutive_stops: int = 6      # 6 losing stops in a row: pause, manual review


SIM = SimParams()
