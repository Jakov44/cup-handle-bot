from datetime import date

import numpy as np
import pandas as pd

from cuphandle import data as D
from cuphandle.calendar import last_complete_session


def daily(dates, px=100.0):
    idx = pd.to_datetime(dates)
    n = len(idx)
    return pd.DataFrame({"Open": np.full(n, px), "High": px + 1, "Low": px - 1,
                         "Close": np.full(n, px), "Volume": np.full(n, 1e6)}, index=idx)


def hourly(day: str):
    idx = pd.date_range(f"{day} 09:30", periods=7, freq="h", tz="America/New_York")
    return pd.DataFrame({"Open": [10, 11, 12, 13, 14, 15, 16.0], "High": [12, 13, 20, 14, 15, 16, 17.0],
                         "Low": [9, 5, 11, 12, 13, 14, 15.0], "Close": [11, 12, 13, 14, 15, 16, 16.5],
                         "Volume": [100.0] * 7}, index=idx)


def test_last_complete_session():
    assert last_complete_session(pd.Timestamp("2026-12-23T17:30Z")) == date(2026, 12, 22)   # market open
    assert last_complete_session(pd.Timestamp("2026-12-23T21:25Z")) == date(2026, 12, 23)   # after close
    assert last_complete_session(pd.Timestamp("2026-12-25T23:00Z")) == date(2026, 12, 24)   # holiday


def test_hourly_to_daily():
    r = D._hourly_to_daily(hourly("2026-12-22"))
    row = r.loc["2026-12-22"]
    assert (row.Open, row.High, row.Low, row.Close, row.Volume) == (10, 20, 5, 16.5, 700)


def test_repair_fills_a_skipped_session(monkeypatch, tmp_path):
    monkeypatch.setattr(D, "CACHE_DIR", tmp_path)
    # Yahoo's daily data skips Tue Dec 22
    result = {"AAA": daily(["2026-12-17", "2026-12-18", "2026-12-21", "2026-12-23"])}

    def fake_download(tickers, **kw):
        assert kw["interval"] == "1h"
        return pd.concat({t: hourly("2026-12-22") for t in tickers}, axis=1)
    monkeypatch.setattr(D.yf, "download", fake_download)

    repaired = D.repair_gaps(result, date(2026, 12, 23))
    assert repaired == [("AAA", "2026-12-22")]
    df = result["AAA"]
    assert pd.Timestamp("2026-12-22") in df.index and df.index.is_monotonic_increasing
    assert df.loc["2026-12-22", "Close"] == 16.5
    assert (tmp_path / "AAA.parquet").exists()


def test_repair_ignores_stale_tickers(monkeypatch):
    result = {"OLD": daily(["2026-08-03", "2026-08-04"])}     # delisted months ago
    monkeypatch.setattr(D.yf, "download", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no download")))
    assert D.repair_gaps(result, date(2026, 12, 23)) == []
