"""Daily scan after the US close (spec section 11, steps 1-5; phase F2: no trading).

For the scan date D it reports:
  * the data check and the market regime,
  * breakout signals with every filter's verdict, ranked, with stop and size,
  * a watchlist of valid cups whose handle is still forming.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Callable

import numpy as np
import pandas as pd

from .config import RISK, SCAN, RiskParams, ScanParams
from .detector import DETECTOR, Analyzer, Bars, DetectorParams
from .filters import passes_liquidity
from .regime import CAUTION, RISK_OFF, breadth, regime, rs_percentiles
from .sizing import initial_stop, position_size

FundamentalsFn = Callable[[list[str]], dict[str, dict]]


def trading_days_until(start: date, end: date) -> int:
    """Weekdays after `start` up to and including `end` (US holidays ignored)."""
    return int(np.busday_count(start + timedelta(days=1), end + timedelta(days=1)))



def evaluate_signal(ticker: str, bars: Bars, s, rs: float | None, regime_state: str, fund: dict,
                    day: date, sector: str | None, equity: float, risk_frac: float,
                    breadth_ok: bool | None = None, sp: ScanParams = SCAN, rp: RiskParams = RISK,
                    unknown_ok: bool = False) -> dict:
    """Every filter's verdict for one breakout signal, plus stop, target and indicative size.

    `unknown_ok` treats an unknown market cap or earnings date as a pass. Only the
    historical replay uses it, because those values are not known for past dates.
    """
    checks = {"regime": regime_state != RISK_OFF, "rs": (rs or 0) >= sp.rs_min}
    mc = fund.get("market_cap")
    checks["market_cap"] = None if mc is None else mc >= sp.min_market_cap
    ne = fund.get("next_earnings")
    days = trading_days_until(day, date.fromisoformat(ne)) if ne else None
    checks["earnings"] = None if days is None else days > sp.earnings_block_days
    if sp.breadth_gate:
        checks["breadth"] = breadth_ok
    # unknown (None) blocks the trade: the conservative choice
    passed = all(v is True or (v is None and unknown_ok) for v in checks.values())

    entry = s.close            # estimate; the real fill is the next open (<= limit)
    stop = initial_stop(entry, s.pattern.handle_low, s.atr14, rp)
    adv = float(bars.volume[max(0, s.t - rp.adv_bars + 1):s.t + 1].mean())
    size = position_size(equity, risk_frac, entry, stop, adv, rp)
    return {
        "ticker": ticker, "sector": sector, **s.to_dict(bars),
        "rs": rs, "market_cap": mc, "next_earnings": ne,
        "earnings_in_days": days, "checks": checks, "passed": passed,
        "entry_estimate": entry, "stop": stop, "stop_dist": (entry - stop) / entry,
        "target_t1": s.pattern.pivot + 0.61 * s.pattern.cup_height,
        "handle_low": s.pattern.handle_low, "adv20": adv,
        # close already above the D+1 limit: fills only if it opens lower (spec 5)
        "extended": s.close > s.limit_price,
        "size": size,
    }


def label_signals(signals: list[dict], rp: RiskParams = RISK) -> None:
    """Rank (spec section 5: highest RS, tightest handle, biggest volume surge) and label.

    The labels ignore open positions; the simulator applies the portfolio limits.
    """
    signals.sort(key=lambda x: (not x["passed"], -(x["rs"] or 0),
                                x["pattern"]["handle_depth"], -x["volume_ratio"]))
    slots = rp.max_new_per_day
    for x in signals:
        if x["passed"] and x["size"]["shares"] > 0 and slots > 0:
            x["action"] = "buy"
            slots -= 1
        elif x["passed"] and x["size"]["shares"] == 0:
            x["action"] = "skip: size rounds to 0"
        elif x["passed"]:
            x["action"] = "skip: daily entry limit"
        else:
            failed = [k for k, v in x["checks"].items() if v is not True]
            x["action"] = "blocked: " + ", ".join(
                k + (" unknown" if x["checks"][k] is None else "") for k in failed)


def run_scan(data: dict[str, pd.DataFrame], sectors: dict[str, str] | None = None,
             asof: str | None = None, fundamentals: FundamentalsFn | None = None,
             equity: float | None = None, dp: DetectorParams = DETECTOR,
             sp: ScanParams = SCAN, rp: RiskParams = RISK) -> dict:
    sectors = sectors or {}
    equity = equity if equity is not None else rp.capital
    spy = data.get(sp.regime_ticker)
    if spy is None:
        raise ValueError(f"{sp.regime_ticker} prices are needed for the regime filter")
    if asof is not None:
        cut = pd.Timestamp(asof)
        data = {t: df[df.index <= cut] for t, df in data.items()}
        spy = data[sp.regime_ticker]
    day = spy.index[-1]
    historical = asof is not None and day.date() < date.today() - timedelta(days=5)

    stocks = {t: df for t, df in data.items() if t != sp.regime_ticker and len(df)}
    fresh = sum(df.index[-1] == day for df in stocks.values())
    fresh_frac = fresh / len(stocks) if stocks else 0.0
    closes = {t: df["Close"].to_numpy(float) for t, df in stocks.items() if df.index[-1] == day}

    out = {
        "asof": str(day.date()),
        "data_check": {"tickers": len(stocks), "with_today": fresh, "fraction": round(fresh_frac, 4),
                       "ok": fresh_frac >= sp.min_fresh_fraction},
        "regime": regime(spy, sp),
        "breadth": breadth(closes),
        "signals": [], "watchlist": [],
    }
    if not out["data_check"]["ok"]:
        out["note"] = "Data incomplete: no scan (kill-switch, spec section 8)."
        return out

    rs = rs_percentiles(closes, sp.rs_lookback)
    state = out["regime"]["state"]
    risk_frac = rp.risk_caution if state == CAUTION else rp.risk_on
    breadth_ok = out["breadth"] is not None and out["breadth"] >= sp.breadth_min

    raw = []
    for t, df in stocks.items():
        if df.index[-1] != day:
            continue
        bars = Bars.from_df(df)
        i = len(bars) - 1
        if not passes_liquidity(bars, i):
            continue
        an = Analyzer(bars, dp)
        s = an.signal_at(i)
        if s is not None:
            raw.append((t, bars, s))
            continue
        p = an.forming_at(i)
        if p is not None:
            out["watchlist"].append({
                "ticker": t, "sector": sectors.get(t), "close": float(bars.close[i]),
                "pivot": p.pivot, "to_pivot": float(p.pivot / bars.close[i] - 1),
                "rs": rs.get(t), "pattern": p.to_dict(bars),
            })

    fund = {}
    if raw and fundamentals is not None and not historical:
        fund = fundamentals([t for t, _, _ in raw])

    for t, bars, s in raw:
        out["signals"].append(evaluate_signal(
            t, bars, s, rs.get(t), state, fund.get(t, {}), day.date(), sectors.get(t),
            equity, risk_frac, breadth_ok, sp, rp))
    label_signals(out["signals"], rp)
    out["watchlist"].sort(key=lambda w: w["to_pivot"])
    out["risk_per_trade"] = 0.0 if state == RISK_OFF else risk_frac
    if historical:
        out["note"] = ("Historical scan: market cap and earnings are only known for today, "
                       "so they show as unknown and block every signal.")
    return out


def summary(scan: dict) -> str:
    """Short plain-text report (for the log, and later Telegram or e-mail)."""
    r = scan["regime"]
    lines = [f"Scan {scan['asof']}: regime {r['state']} (SPY {r['close']:.2f}, "
             f"50 DMA {r['sma50']:.2f}, 200 DMA {r['sma200']:.2f})"]
    if scan.get("breadth") is not None:
        lines.append(f"Breadth: {scan['breadth']:.0%} of stocks above their 50 DMA")
    dc = scan["data_check"]
    lines.append(f"Data: {dc['with_today']}/{dc['tickers']} tickers have today's bar")
    if scan.get("note"):
        lines.append(scan["note"])
    lines.append(f"Signals: {len(scan['signals'])}")
    for x in scan["signals"]:
        ext = " EXTENDED (close above limit)" if x.get("extended") else ""
        lines.append(f"  {x['ticker']:6s} {x['action']:28s}{ext} close {x['close']:.2f} pivot "
                     f"{x['pattern']['pivot']:.2f} limit {x['limit_price']:.2f} stop {x['stop']:.2f} "
                     f"RS {x['rs'] or 0:.0f} vol {x['volume_ratio']:.1f}x "
                     f"shares {x['size']['shares']}")
    lines.append(f"Watchlist (forming handles): {len(scan['watchlist'])}")
    for w in scan["watchlist"][:10]:
        lines.append(f"  {w['ticker']:6s} {w['to_pivot']:+.1%} to pivot {w['pivot']:.2f}, "
                     f"handle {w['pattern']['handle_bars']} bars, RS {w['rs'] or 0:.0f}")
    return "\n".join(lines)
