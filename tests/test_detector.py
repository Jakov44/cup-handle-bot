import numpy as np
import pandas as pd
import pytest

from dataclasses import replace

from cuphandle.config import DETECTOR
from cuphandle.detector import Analyzer, Bars, find_pattern


def make_series(
    cup_depth=0.22, cup_bars=90, handle_bars=10, handle_depth=0.05,
    handle_vol=0.6, breakout_vol=2.2, v_shape=False, prior_rise=0.40, seed=0,
):
    """Build a clean synthetic Cup & Handle followed by a breakout bar.

    Returns (DataFrame, index_of_breakout_bar).
    """
    rng = np.random.default_rng(seed)
    closes = []
    # flat-ish start so the 200 DMA exists, then the prior uptrend into the left rim
    closes += list(np.full(150, 100.0))
    rim = 100.0 * (1 + prior_rise)
    closes += list(np.linspace(100.0, rim, 130))
    # cup
    x = np.linspace(0, 1, cup_bars)
    if v_shape:
        shape = 1 - np.abs(2 * x - 1)          # V
    else:
        shape = np.sin(np.pi * x) ** 0.6        # rounded U (wide bottom)
    cup = rim * (1 - cup_depth * shape)
    cup[-1] = rim * 0.99                        # right rim slightly below left rim
    closes += list(cup[1:])
    # handle: drift down then flat
    right_rim = cup[-1]
    hx = np.linspace(0, 1, handle_bars)
    handle = right_rim * (1 - handle_depth * np.sin(np.pi * hx / 1.3) * 0.95)
    closes += list(handle[1:])
    closes = np.array(closes)
    n = len(closes)
    noise = rng.normal(0, 0.0015, n)
    close = closes * (1 + noise)
    high = close * 1.004
    low = close * 0.996
    vol = np.full(n, 1_000_000.0)
    rr = n - handle_bars + 0                    # first handle bar after the right rim
    vol[rr:] = 1_000_000.0 * handle_vol
    # make the right rim the clear high of the handle
    high[n - handle_bars] = right_rim * 1.006
    # breakout bar
    bo_close = right_rim * 1.03
    close = np.append(close, bo_close)
    high = np.append(high, bo_close * 1.002)
    low = np.append(low, right_rim * 0.995)
    vol = np.append(vol, 1_000_000.0 * breakout_vol)
    open_ = np.concatenate([[close[0]], close[:-1]])
    idx = pd.bdate_range("2020-01-01", periods=len(close))
    df = pd.DataFrame({"Open": open_, "High": high, "Low": low, "Close": close, "Volume": vol}, index=idx)
    return df, len(close) - 1


def test_detects_clean_cup_and_handle():
    df, t = make_series()
    bars = Bars.from_df(df)
    pat = find_pattern(bars, t - 1)
    assert pat is not None
    assert 0.12 <= pat.cup_depth <= 0.35
    assert 5 <= pat.handle_bars <= 20
    assert pat.left_rim < pat.bottom < pat.right_rim <= pat.handle_end


def test_breakout_signal():
    df, t = make_series()
    an = Analyzer(Bars.from_df(df))
    sig = an.signal_at(t)
    assert sig is not None
    assert sig.volume_ratio >= 1.4
    assert sig.limit_price == pytest.approx(sig.pattern.pivot * 1.05)
    # only the breakout day fires
    assert [s.t for s in an.all_signals()] == [t]


def test_watchlist_before_breakout():
    df, t = make_series()
    an = Analyzer(Bars.from_df(df))
    assert an.forming_at(t - 1) is not None


@pytest.mark.parametrize("kwargs", [
    dict(cup_depth=0.50),          # too deep
    dict(cup_depth=0.08, handle_depth=0.01),  # too shallow
    dict(v_shape=True),            # V, not U
    dict(cup_depth=0.33, handle_depth=0.14),  # handle deeper than 12%
    dict(handle_vol=1.5),          # handle volume too high
    dict(prior_rise=0.10),         # no prior uptrend
    dict(cup_bars=20),             # cup too short
    dict(handle_bars=3),           # handle too short
    dict(handle_bars=30),          # handle too long
])
def test_rejects_bad_patterns(kwargs):
    df, t = make_series(**kwargs)
    assert find_pattern(Bars.from_df(df), t - 1) is None


def test_no_signal_without_volume():
    df, t = make_series(breakout_vol=1.1)
    assert Analyzer(Bars.from_df(df)).signal_at(t) is None


def test_causal_no_lookahead():
    """Appending future bars must not change the pattern found at e."""
    df, t = make_series()
    p1 = find_pattern(Bars.from_df(df), t - 1)
    extra = df.iloc[-1:].copy()
    future = pd.concat([df] + [extra.set_axis([df.index[-1] + pd.offsets.BDay(i)]) for i in range(1, 30)])
    p2 = find_pattern(Bars.from_df(future), t - 1)
    assert p1 == p2


def test_rejects_staircase_right_rim_far_above_left():
    """Right rim more than 5% above the left rim is a staircase, not a cup."""
    df, t = make_series()
    pat = find_pattern(Bars.from_df(df), t - 1)
    n = len(df)
    # lift the right side of the cup (and the handle) by 15%
    ramp = np.concatenate([np.ones(pat.bottom),
                           np.linspace(1, 1.15, pat.right_rim - pat.bottom),
                           np.full(n - pat.right_rim, 1.15)])
    df2 = df.copy()
    for col in ("Open", "High", "Low", "Close"):
        df2[col] = df2[col] * ramp
    assert find_pattern(Bars.from_df(df2), t - 1) is None
    # ...and it is exactly the right_rim_max rule that rejects it
    assert find_pattern(Bars.from_df(df2), t - 1, replace(DETECTOR, right_rim_max=9)) is not None


def test_spike_low_does_not_set_cup_bottom():
    df, t = make_series()
    pat = find_pattern(Bars.from_df(df), t - 1)
    df2 = df.copy()
    df2.iloc[pat.bottom, df2.columns.get_loc("Low")] *= 0.80   # one-day spike low
    pat2 = find_pattern(Bars.from_df(df2), t - 1)
    assert pat2 is not None
    assert pat2.bottom_price == pytest.approx(pat.bottom_price)
