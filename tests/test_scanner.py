import numpy as np
import pandas as pd
import pytest

from cuphandle.regime import CAUTION, RISK_OFF, RISK_ON, regime, rs_percentiles
from cuphandle.scanner import run_scan, trading_days_until
from cuphandle.sizing import initial_stop, position_size
from test_detector import make_series


def spy_from(closes):
    idx = pd.bdate_range("2019-01-01", periods=len(closes))
    c = np.asarray(closes, float)
    return pd.DataFrame({"Open": c, "High": c * 1.002, "Low": c * 0.998, "Close": c,
                         "Volume": np.full(len(c), 1e8)}, index=idx)


def test_regime_states():
    up = np.linspace(100, 200, 300)
    assert regime(spy_from(up))["state"] == RISK_ON
    # sharp drop below the 200 DMA
    assert regime(spy_from(np.concatenate([up, [150]])))["state"] == RISK_OFF
    # dip below the 50 DMA but still above the 200 DMA
    assert regime(spy_from(np.concatenate([up, [185]])))["state"] == CAUTION


def test_rs_percentiles():
    closes = {f"T{i}": np.linspace(100, 100 + 10 * i, 300) for i in range(10)}
    rs = rs_percentiles(closes, 252)
    assert rs["T9"] == pytest.approx(100)
    assert rs["T0"] == pytest.approx(10)


def test_initial_stop_rules():
    # handle low far away -> capped at 8%
    assert initial_stop(100, 80, 2) == pytest.approx(92)
    # handle low just below entry -> widened to 3.5%
    assert initial_stop(100, 99, 1) == pytest.approx(96.5)
    # normal case: handle low - 0.25 ATR
    assert initial_stop(100, 95, 4) == pytest.approx(94)


def test_position_size_examples_from_spec():
    # spec section 7 table: 30k, 0.5% risk, 7.5% stop -> ~2000 position, 150 risk
    s = position_size(30_000, 0.005, 100, 92.5, avg_volume=1e7)
    assert s["shares"] == 20 and s["risk"] == pytest.approx(150)
    # 1% risk, 4% stop -> formula 7500, capped at 20% = 6000
    s = position_size(30_000, 0.01, 100, 96, avg_volume=1e7)
    assert s["shares"] == 60 and s["limited_by"] == "20% of capital"
    # thin stock: 1% of average volume
    s = position_size(30_000, 0.005, 100, 92.5, avg_volume=500)
    assert s["shares"] == 5 and s["limited_by"] == "1% of volume"


def test_trading_days_until():
    from datetime import date
    # Fri 2026-12-18 -> Fri 2027-01-01: 10 weekdays, but Christmas and New Year's Day
    # are NYSE holidays, so 8 sessions
    assert trading_days_until(date(2026, 12, 18), date(2027, 1, 1)) == 8


def _universe():
    df, t = make_series()
    pre = pd.DataFrame({c: [df[c].iloc[0]] * 200 for c in df.columns},
                       index=pd.bdate_range(end=df.index[0] - pd.offsets.BDay(1), periods=200))
    df = pd.concat([pre, df])
    df.index = pd.bdate_range("2018-01-01", periods=len(df))
    spy = spy_from(np.linspace(300, 450, len(df)))
    spy.index = df.index
    # other stocks so RS has a cross-section; the pattern stock rose the most
    others = {f"X{i}": spy_from(np.linspace(100, 100 + i, len(df))).set_axis(df.index)
              for i in range(9)}
    return {"AAA": df, "SPY": spy, **others}


def fund_ok(tickers):
    return {t: {"market_cap": 5e9, "next_earnings": "2099-01-01"} for t in tickers}


def test_scan_end_to_end_buy():
    scan = run_scan(_universe(), fundamentals=fund_ok)
    assert scan["regime"]["state"] == RISK_ON
    sig = [x for x in scan["signals"] if x["ticker"] == "AAA"]
    assert sig and sig[0]["action"] == "buy"
    assert sig[0]["size"]["shares"] > 0
    assert sig[0]["stop"] < sig[0]["entry_estimate"]


def test_scan_blocks_on_unknown_or_near_earnings():
    scan = run_scan(_universe(), fundamentals=lambda ts: {t: {} for t in ts})
    assert scan["signals"][0]["action"].startswith("blocked")
    asof = pd.Timestamp(scan["asof"]).date()
    near = (asof + pd.offsets.BDay(3)).date().isoformat()
    scan = run_scan(_universe(), fundamentals=lambda ts: {t: {"market_cap": 5e9, "next_earnings": near} for t in ts})
    assert scan["signals"][0]["checks"]["earnings"] is False


def test_scan_stops_on_stale_data():
    data = _universe()
    for t in [f"X{i}" for i in range(5)]:
        data[t] = data[t].iloc[:-3]
    scan = run_scan(data, fundamentals=fund_ok)
    assert not scan["data_check"]["ok"] and scan["signals"] == []
