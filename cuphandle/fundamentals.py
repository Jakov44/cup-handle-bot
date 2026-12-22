"""Market cap and next earnings date from Yahoo, fetched only for candidates and cached.

Both are *current* values: a scan run for a past date (--asof) cannot check them
historically, so it reports them as unknown instead of using today's values.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yfinance as yf

log = logging.getLogger(__name__)
CACHE = Path("data/fundamentals.json")
MAX_AGE_DAYS = 3


def _load() -> dict:
    return json.loads(CACHE.read_text()) if CACHE.exists() else {}


def _fetch(ticker: str) -> dict:
    tk = yf.Ticker(ticker)
    out = {"fetched": datetime.now(timezone.utc).date().isoformat(),
           "market_cap": None, "next_earnings": None}
    try:
        out["market_cap"] = float(tk.fast_info["marketCap"])
    except Exception as exc:
        log.warning("%s: market cap unavailable (%s)", ticker, exc)
    try:
        dates = (tk.calendar or {}).get("Earnings Date") or []
        future = sorted(d for d in dates if isinstance(d, date))
        out["next_earnings"] = future[0].isoformat() if future else None
    except Exception as exc:
        log.warning("%s: earnings date unavailable (%s)", ticker, exc)
    return out


def get(tickers: list[str]) -> dict[str, dict]:
    cache = _load()
    today = datetime.now(timezone.utc).date()
    for t in tickers:
        c = cache.get(t)
        stale = c is None or date.fromisoformat(c["fetched"]) < today - timedelta(days=MAX_AGE_DAYS)
        # an earnings date that has passed means a new one should be known
        if c and c.get("next_earnings") and date.fromisoformat(c["next_earnings"]) < today:
            stale = True
        if stale:
            cache[t] = _fetch(t)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache, indent=1, sort_keys=True))
    return {t: cache[t] for t in tickers}
