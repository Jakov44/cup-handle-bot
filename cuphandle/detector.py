"""Cup & Handle detector (spec section 4) and breakout signal (spec section 5).

Everything works on daily bars and is causal: evaluating a pattern whose
handle ends at index `e` only uses bars 0..e, so the same code serves the
live scanner and the backtest (spec section 10).

Operationalisation choices that the spec leaves open (to be checked in the
F0 visual review):
  * Right rim = highest high in the last `handle_max_bars` bars; the handle
    runs from the right rim to the evaluation bar. If a higher high (beyond
    the 1% plateau tolerance) exists between the cup bottom and the right
    rim, the real handle is longer than the limit and the pattern is rejected.
  * Left rim = a local high (+/- 5 bars) that no bar between it and the cup
    bottom exceeds. If several left rims are valid, the highest one wins
    (the outer cup), so nested cups are ignored as v1 requires.
  * "Handle in the upper half of the cup" = handle low above the midpoint
    between the cup bottom and the left rim.
  * The cup bottom (and so the cup depth and the U-shape band) uses the
    lowest *close*, so a single-day spike low does not define the cup.
    Rims and the handle use highs and lows.
  * The right rim may be at most 5% above the left rim (`right_rim_max`).
    This rule is not in the spec; it was added after the F0 review showed
    staircases passing as cups.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

import numpy as np
import pandas as pd

from .config import DETECTOR, SIGNAL, DetectorParams, SignalParams
from .indicators import atr, sma


@dataclass
class Bars:
    """Daily OHLCV as numpy arrays (split/dividend adjusted)."""
    dates: np.ndarray
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray

    @classmethod
    def from_df(cls, df: pd.DataFrame) -> "Bars":
        df = df.dropna(subset=["Open", "High", "Low", "Close"])
        return cls(
            dates=df.index.to_numpy(),
            open=df["Open"].to_numpy(float),
            high=df["High"].to_numpy(float),
            low=df["Low"].to_numpy(float),
            close=df["Close"].to_numpy(float),
            volume=df["Volume"].fillna(0).to_numpy(float),
        )

    def __len__(self) -> int:
        return len(self.close)


@dataclass
class Pattern:
    left_rim: int
    bottom: int
    right_rim: int
    handle_end: int
    left_rim_price: float
    bottom_price: float
    pivot: float
    handle_low: float
    cup_depth: float          # fraction of left rim
    handle_depth: float       # fraction of pivot
    cup_bars: int
    handle_bars: int
    prior_rise: float
    u_frac: float
    bottom_pos: float
    handle_vol_ratio: float

    @property
    def cup_height(self) -> float:
        """Bulkowski: right rim minus cup low (used for target T1)."""
        return self.pivot - self.bottom_price

    def to_dict(self, bars: Bars | None = None) -> dict:
        d = asdict(self)
        if bars is not None:
            for k in ("left_rim", "bottom", "right_rim", "handle_end"):
                d[k + "_date"] = str(pd.Timestamp(bars.dates[d[k]]).date())
        return d


def find_pattern(bars: Bars, e: int, p: DetectorParams = DETECTOR) -> Pattern | None:
    """Return the Cup & Handle whose handle ends at bar `e`, or None."""
    h, lo, c, v = bars.high, bars.low, bars.close, bars.volume
    if e < p.cup_min_bars + p.handle_max_bars + p.rim_peak_halfwidth:
        return None

    # --- right rim / pivot / handle ---
    w0 = max(0, e - p.handle_max_bars + 1)
    r = w0 + int(np.argmax(h[w0:e + 1]))
    handle_bars = e - r + 1
    if handle_bars < p.handle_min_bars:
        return None
    pivot = h[r]
    handle_low = lo[r:e + 1].min()
    # no close above the pivot inside the handle (otherwise it already broke out)
    if r < e and c[r + 1:e + 1].max() > pivot * SIGNAL.breakout_margin:
        return None
    vol_avg = v[max(0, e - p.vol_avg_bars + 1):e + 1].mean()
    handle_vol_ratio = v[r:e + 1].mean() / vol_avg if vol_avg > 0 else np.inf
    if handle_vol_ratio >= p.handle_vol_ratio_max:
        return None
    handle_depth = (pivot - handle_low) / pivot
    if handle_depth > p.handle_depth_max:
        return None

    # --- left rim candidates ---
    best: Pattern | None = None
    l_hi = r - p.cup_min_bars
    l_lo = max(p.rim_peak_halfwidth, r - p.cup_max_bars)
    for l in range(l_hi, l_lo - 1, -1):
        hl = h[l]
        if hl < h[l - p.rim_peak_halfwidth:l + p.rim_peak_halfwidth + 1].max():
            continue                                  # not a local high
        if best is not None and hl <= best.left_rim_price:
            continue                                  # an outer, higher rim already found
        b = l + int(np.argmin(c[l:r + 1]))
        low_b = c[b]                                  # lowest close, not a spike low
        if h[l + 1:b + 1].max(initial=-np.inf) > hl:
            continue                                  # something above the left rim
        depth_abs = hl - low_b
        cup_depth = depth_abs / hl
        if not (p.cup_depth_min <= cup_depth <= p.cup_depth_max):
            continue
        cup_bars = r - l
        bottom_pos = (b - l) / cup_bars
        if not (p.bottom_zone[0] <= bottom_pos <= p.bottom_zone[1]):
            continue
        if not (p.right_rim_min * hl <= pivot <= p.right_rim_max * hl):
            continue
        # pivot must be the highest high since the bottom (plateau tolerance)
        if b < r and h[b:r].max() > pivot * (1 + p.pivot_tolerance):
            continue
        # U-shape: enough closes in the lower band of the cup
        band = low_b + p.u_band * depth_abs
        u_frac = float((c[l:r + 1] <= band).mean())
        if u_frac < p.u_min_frac:
            continue
        # handle vs cup
        if pivot - handle_low > p.handle_depth_vs_cup_max * depth_abs:
            continue
        if handle_low < low_b + 0.5 * depth_abs:
            continue
        # prior uptrend into the left rim
        base = c[max(0, l - p.prior_rise_lookback):l + 1].min()
        prior_rise = hl / base - 1
        if prior_rise < p.prior_rise_min:
            continue
        best = Pattern(
            left_rim=l, bottom=b, right_rim=r, handle_end=e,
            left_rim_price=float(hl), bottom_price=float(low_b), pivot=float(pivot),
            handle_low=float(handle_low), cup_depth=float(cup_depth),
            handle_depth=float(handle_depth), cup_bars=int(cup_bars),
            handle_bars=int(handle_bars), prior_rise=float(prior_rise),
            u_frac=u_frac, bottom_pos=float(bottom_pos),
            handle_vol_ratio=float(handle_vol_ratio),
        )
    return best


@dataclass
class Signal:
    """Breakout on the close of day `t` -> buy order for day t+1 (spec section 5)."""
    t: int
    pattern: Pattern
    close: float
    volume_ratio: float
    close_in_range: float
    atr14: float
    sma200: float
    limit_price: float          # pivot * 1.05

    def to_dict(self, bars: Bars | None = None) -> dict:
        d = {k: getattr(self, k) for k in
             ("t", "close", "volume_ratio", "close_in_range", "atr14", "sma200", "limit_price")}
        if bars is not None:
            d["date"] = str(pd.Timestamp(bars.dates[self.t]).date())
        d["pattern"] = self.pattern.to_dict(bars)
        return d


class Analyzer:
    """Precomputes indicators once per ticker, then evaluates any day cheaply."""

    def __init__(self, bars: Bars, dp: DetectorParams = DETECTOR, sp: SignalParams = SIGNAL):
        self.bars, self.dp, self.sp = bars, dp, sp
        self.sma200 = sma(bars.close, sp.trend_sma)
        self.vol50 = sma(bars.volume, dp.vol_avg_bars)
        self.atr = atr(bars.high, bars.low, bars.close, sp.atr_period)

    def _breakout_prefilter(self, t: int) -> bool:
        b, sp = self.bars, self.sp
        if t < 1 or np.isnan(self.sma200[t]) or np.isnan(self.vol50[t - 1]):
            return False
        if b.close[t] <= self.sma200[t]:
            return False
        if b.volume[t] < sp.breakout_vol_ratio * self.vol50[t - 1]:
            return False
        rng = b.high[t] - b.low[t]
        if rng > 0 and (b.close[t] - b.low[t]) / rng < sp.close_in_range_min:
            return False
        # cheapest necessary condition: above the highs of the shortest possible handle
        k = self.dp.handle_min_bars
        return b.close[t] > b.high[max(0, t - k):t].max() * sp.breakout_margin

    def signal_at(self, t: int) -> Signal | None:
        """Breakout signal on the close of day t (regime/earnings checked elsewhere)."""
        if not self._breakout_prefilter(t):
            return None
        pat = find_pattern(self.bars, t - 1, self.dp)
        if pat is None or self.bars.close[t] <= pat.pivot * self.sp.breakout_margin:
            return None
        b = self.bars
        rng = b.high[t] - b.low[t]
        return Signal(
            t=t, pattern=pat, close=float(b.close[t]),
            volume_ratio=float(b.volume[t] / self.vol50[t - 1]),
            close_in_range=float((b.close[t] - b.low[t]) / rng) if rng > 0 else 1.0,
            atr14=float(self.atr[t]), sma200=float(self.sma200[t]),
            limit_price=float(pat.pivot * self.sp.entry_limit),
        )

    def forming_at(self, t: int) -> Pattern | None:
        """Watchlist: a valid cup with a handle still forming at day t (no breakout yet)."""
        if np.isnan(self.sma200[t]) or self.bars.close[t] <= self.sma200[t]:
            return None
        return find_pattern(self.bars, t, self.dp)

    def all_signals(self, start: int = 0) -> list[Signal]:
        """Every historical breakout (for the F0 review and, later, the backtest)."""
        out = []
        for t in range(max(start, 1), len(self.bars)):
            s = self.signal_at(t)
            if s is not None:
                out.append(s)
        return out
