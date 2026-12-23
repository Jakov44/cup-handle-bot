"""Drives the portfolio engine: the live daily step and the historical replay."""
from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from .config import DETECTOR, RISK, SCAN, SIGNAL, DetectorParams
from .detector import Analyzer, Bars
from .filters import passes_liquidity
from .indicators import atr
from .portfolio import Simulator, State
from .regime import CAUTION, regime_series
from .scanner import evaluate_signal, label_signals

log = logging.getLogger(__name__)
STATE_FILE = Path("output/portfolio.json")


class Prices:
    """price(ticker, day) -> {"open","high","low","close","atr"} or None."""

    def __init__(self, data: dict[str, pd.DataFrame]):
        self.data = data
        self._rows: dict[str, dict] = {}

    def _table(self, ticker: str) -> dict:
        if ticker not in self._rows:
            df = self.data.get(ticker)
            if df is None or df.empty:
                self._rows[ticker] = {}
            else:
                a = atr(df["High"].to_numpy(float), df["Low"].to_numpy(float),
                        df["Close"].to_numpy(float), SIGNAL.atr_period)
                self._rows[ticker] = {
                    ts.date(): {"open": o, "high": h, "low": low, "close": c, "atr": x}
                    for ts, o, h, low, c, x in zip(df.index, df["Open"], df["High"], df["Low"],
                                                   df["Close"], a)
                }
        return self._rows[ticker]

    def __call__(self, ticker: str, day: date) -> dict | None:
        return self._table(ticker).get(day)


def load_state(path: Path = STATE_FILE) -> State | None:
    return State.from_dict(json.loads(path.read_text())) if path.exists() else None


def save_state(state: State, path: Path = STATE_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state.to_dict(), indent=1, default=float))


def run_daily(data: dict[str, pd.DataFrame], scan: dict, earnings_fn=None,
              path: Path = STATE_FILE, scan_fn=None) -> State:
    """One live simulation step for the scan date, catching up on missed sessions first.

    A missed session (the job did not run, or Yahoo had no prices yet) is replayed
    in order: with `scan_fn(day)` it gets its own scan and orders, as if the job had
    run that evening; without it, only stops and exits are applied.
    """
    state = load_state(path) or State.new(RISK.capital)
    sim = Simulator(state)
    prices = Prices(data)
    today = date.fromisoformat(scan["asof"])
    spy_days = {ts.date() for ts in data[SCAN.regime_ticker].index}
    last = date.fromisoformat(state.last_date) if state.last_date else None
    missed = sorted(d for d in spy_days if last is not None and last < d < today)
    for d in missed:
        log.warning("catching up missed session %s", d)
        sim.step(d, prices, scan_fn(d) if scan_fn else None)
    held = [p.ticker for p in state.positions]
    earnings = {}
    if held and earnings_fn is not None:
        earnings = {t: f.get("next_earnings") for t, f in earnings_fn(held).items()}
    sim.step(today, prices, scan, earnings)
    save_state(state, path)
    return state


def replay(data: dict[str, pd.DataFrame], sectors: dict[str, str], start: str, end: str | None = None,
           dp: DetectorParams = DETECTOR, capital: float = RISK.capital) -> State:
    """Historical simulation with the live engine.

    Market cap and earnings dates are not known for past dates, so they count as
    passed (no earnings reduction either). Halts (drawdown, losing streak) are
    logged and cleared at once, as if reviewed, so the replay keeps trading. The universe is today's index lists, so
    results carry survivorship bias: this is a check of the engine, not the F1 backtest.
    """
    spy = data[SCAN.regime_ticker]
    reg = regime_series(spy)
    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end) if end else spy.index[-1]
    days = [d for d in reg.index if start_ts <= d <= end_ts]

    stocks = {t: df for t, df in data.items() if t != SCAN.regime_ticker and len(df)}
    panel = pd.DataFrame({t: df["Close"] for t, df in stocks.items()}).reindex(spy.index)
    rets = panel / panel.shift(SCAN.rs_lookback) - 1
    rs = rets.rank(axis=1, pct=True) * 100

    log.info("precomputing signals for %d tickers", len(stocks))
    by_day: dict[pd.Timestamp, list] = {}
    for t, df in stocks.items():
        bars = Bars.from_df(df)
        idx = df.index
        first = int(np.searchsorted(idx, start_ts))
        for s in Analyzer(bars, dp).all_signals(max(1, first)):
            d = idx[s.t]
            if d <= end_ts and passes_liquidity(bars, s.t):
                by_day.setdefault(d, []).append((t, bars, s))

    sim = Simulator(State.new(capital), auto_resume=True)
    prices = Prices(data)
    for d in days:
        row = reg.loc[d]
        state = str(row["state"])
        risk_frac = RISK.risk_caution if state == CAUTION else RISK.risk_on
        eq = sim.last_equity()
        sigs = [evaluate_signal(t, bars, s, _num(rs.at[d, t]), state, {}, d.date(), sectors.get(t),
                                eq, risk_frac, unknown_ok=True)
                for t, bars, s in by_day.get(d, [])]
        label_signals(sigs)
        scan = {"asof": str(d.date()), "data_check": {"ok": True}, "signals": sigs,
                "regime": {"state": state, "close": float(row["close"]),
                           "sma50": float(row["sma50"]), "sma200": float(row["sma200"])}}
        sim.step(d.date(), prices, scan)
    return sim.s


def _num(x) -> float | None:
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else float(x)
