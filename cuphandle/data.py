"""Daily price data from Yahoo Finance (yfinance), cached as one parquet file per ticker.

Prices are split- and dividend-adjusted (auto_adjust=True), as spec section 10 asks.
The first run downloads the full history; later runs only fetch the last few days.

Two guards against Yahoo's daily data, both checked against the NYSE calendar:
  * a bar for a session that has not closed yet (a partial day) is dropped;
  * a finished session missing from the daily data is rebuilt from Yahoo's hourly
    bars (regular hours). Yahoo sometimes skips a whole day in its daily series
    (Dec 22, 2026). When the official daily bar appears later, the regular refresh
    replaces the rebuilt one. Hourly volume can differ a little from the official
    daily volume.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import pandas as pd
import yfinance as yf

from .calendar import last_complete_session, sessions

log = logging.getLogger(__name__)
REPAIRS: list[tuple[str, str]] = []      # (ticker, date) rebuilt from hourly bars in this run
REPAIR_SESSIONS = 10                     # how far back missing sessions are looked for
CACHE_DIR = Path("data/prices")
COLS = ["Open", "High", "Low", "Close", "Volume"]


def _path(ticker: str) -> Path:
    return CACHE_DIR / f"{ticker}.parquet"


def load_cached(ticker: str) -> pd.DataFrame | None:
    p = _path(ticker)
    return pd.read_parquet(p) if p.exists() else None


def _download(tickers: list[str], **kw) -> dict[str, pd.DataFrame]:
    raw = yf.download(tickers, auto_adjust=True, group_by="ticker", threads=True,
                      progress=False, **kw)
    out = {}
    if raw is None or raw.empty:
        return out
    for t in tickers:
        try:
            df = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
        except KeyError:
            continue
        df = df[[c for c in COLS if c in df.columns]].dropna(subset=["Close"])
        if not df.empty:
            df.index = pd.to_datetime(df.index).tz_localize(None)
            out[t] = df
    return out


def _hourly_to_daily(h: pd.DataFrame) -> pd.DataFrame:
    """Aggregate regular-hours hourly bars to one OHLCV row per New York date."""
    h = h.dropna(subset=["Close"])
    if h.empty:
        return h
    idx = pd.to_datetime(h.index)
    idx = idx.tz_convert("America/New_York") if idx.tz is not None else idx
    day = pd.to_datetime(idx.date)
    g = h.groupby(day)
    return pd.DataFrame({"Open": g["Open"].first(), "High": g["High"].max(), "Low": g["Low"].min(),
                         "Close": g["Close"].last(), "Volume": g["Volume"].sum()})


def repair_gaps(result: dict[str, pd.DataFrame], last_session, batch: int = 50) -> list[tuple[str, str]]:
    """Fill finished sessions missing from the daily data with bars built from hourly data."""
    expected = sessions(last_session - pd.Timedelta(days=30), last_session)[-REPAIR_SESSIONS:]
    need: dict[str, list] = {}
    for t, df in result.items():
        if df.empty or df.index[-1].date() < expected[0]:
            continue                                   # stale ticker (delisted, acquired): skip
        have = set(df.index.date)
        missing = [d for d in expected if d not in have and d >= df.index[0].date()]
        if missing:
            need[t] = missing
    if not need:
        return []
    log.warning("%d tickers miss sessions in Yahoo's daily data; rebuilding from hourly bars", len(need))
    repaired = []
    names = sorted(need)
    start = min(d for ds in need.values() for d in ds)
    for i in range(0, len(names), batch):
        chunk = names[i:i + batch]
        try:
            raw = yf.download(chunk, start=str(start), end=str(last_session + pd.Timedelta(days=1)),
                              interval="1h", auto_adjust=True, group_by="ticker", threads=True,
                              progress=False, prepost=False)
        except Exception as exc:
            log.warning("hourly download failed: %s", exc)
            continue
        for t in chunk:
            try:
                h = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
            except KeyError:
                continue
            daily = _hourly_to_daily(h[[c for c in COLS if c in h.columns]])
            rows = daily[daily.index.isin(pd.to_datetime(need[t]))]
            if rows.empty:
                continue
            df = pd.concat([result[t], rows]).sort_index()
            df = df[~df.index.duplicated(keep="first")]
            df.to_parquet(_path(t))
            result[t] = df
            repaired += [(t, str(d.date())) for d in rows.index]
        time.sleep(1.0)
    log.warning("rebuilt %d missing daily bars from hourly data", len(repaired))
    return repaired


def update_prices(tickers: list[str], years: int = 16, batch: int = 100,
                  pause: float = 1.0) -> dict[str, pd.DataFrame]:
    """Bring the cache up to date and return {ticker: DataFrame}."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    last_session = last_complete_session()
    cutoff = pd.Timestamp(last_session)
    result: dict[str, pd.DataFrame] = {}
    fresh, stale = [], {}
    for t in tickers:
        df = load_cached(t)
        if df is None or df.empty:
            fresh.append(t)
        else:
            stale.setdefault(df.index[-1] - pd.Timedelta(days=10), []).append(t)
            result[t] = df

    def run(group: list[str], **kw):
        for i in range(0, len(group), batch):
            chunk = group[i:i + batch]
            for attempt in range(3):
                try:
                    got = _download(chunk, **kw)
                    break
                except Exception as exc:  # network hiccups / rate limits
                    log.warning("download failed (%s), retry %d", exc, attempt + 1)
                    time.sleep(5 * (attempt + 1))
            else:
                got = {}
            for t, new in got.items():
                old = result.get(t)
                df = new if old is None else pd.concat([old, new])
                df = df[~df.index.duplicated(keep="last")].sort_index()
                df = df[df.index <= cutoff]            # no partial bar of an open session
                df.to_parquet(_path(t))
                result[t] = df
            time.sleep(pause)

    if fresh:
        log.info("full download for %d tickers", len(fresh))
        run(fresh, period=f"{years}y")
    # incremental updates, grouped by week of the start date, so one ticker
    # whose data stopped long ago (delisted, acquired) does not force every
    # ticker to re-download months of history
    groups: dict[pd.Timestamp, list[str]] = {}
    for s, ts in stale.items():
        week = (s - pd.Timedelta(days=s.weekday())).normalize()
        groups.setdefault(week, []).extend(ts)
    for start in sorted(groups):
        group = groups[start]
        log.info("incremental update for %d tickers from %s", len(group), start.date())
        run(group, start=start.strftime("%Y-%m-%d"))
    for t, df in result.items():                      # cached rows past the cutoff, too
        if len(df) and df.index[-1] > cutoff:
            result[t] = df[df.index <= cutoff]
    REPAIRS[:] = repair_gaps(result, last_session)
    return result
