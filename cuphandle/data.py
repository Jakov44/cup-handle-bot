"""Daily price data from Yahoo Finance (yfinance), cached as one parquet file per ticker.

Prices are split- and dividend-adjusted (auto_adjust=True), as spec section 10 asks.
The first run downloads the full history; later runs only fetch the last few days.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import pandas as pd
import yfinance as yf

log = logging.getLogger(__name__)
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


def update_prices(tickers: list[str], years: int = 16, batch: int = 100,
                  pause: float = 1.0) -> dict[str, pd.DataFrame]:
    """Bring the cache up to date and return {ticker: DataFrame}."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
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
    return result
