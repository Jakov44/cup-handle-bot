"""Exports the data the dashboard (docs/index.html, served by GitHub Pages) reads.

docs/data/accounts.json        list of accounts shown in the selector
docs/data/<account>.json       one account: report, equity curve vs SPY, positions,
                               orders, trades, events
docs/data/scan.json            the latest scan: regime, signals, watchlist
docs/charts/*.png              charts for today's signals and the top of the watchlist
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pandas as pd

from .charts import plot_pattern
from .config import DETECTOR, RISK, SIM, DetectorParams
from .detector import Bars, find_pattern
from .stats import report

SITE = Path("docs")
WATCH_CHARTS = 12

ACCOUNTS = [
    {"id": "live", "label": "Live simulation", "state": "output/portfolio.json",
     "note": "Runs every weekday after the US close, from Dec 21, 2026, with the spec's values."},
    {"id": "replay-spec", "label": "Replay 2012-2026, spec values", "state": "output/replay/spec/portfolio.json",
     "note": "The same engine over history with the spec's values (U-shape rule at 25%). "
             "Survivorship bias, no earnings or market-cap filter: an engine check, not the F1 backtest."},
    {"id": "replay-u0", "label": "Replay 2012-2026, U rule off", "state": "output/replay/u0/portfolio.json",
     "note": "As the spec replay, but with the U-shape rule switched off while the F0 review "
             "decides its threshold. Same caveats."},
]


def _num(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if x != x else round(x, 6)


def export_account(acc: dict, state: dict, data: dict[str, pd.DataFrame]) -> dict:
    spy = data["SPY"]["Close"]
    rep = report(state, spy)
    curve = state["equity_curve"]
    dates = [pd.Timestamp(e["date"]) for e in curve]
    spy_on = spy.reindex(dates, method="ffill") if dates else spy.iloc[:0]
    positions = []
    for p in state["positions"]:
        df = data.get(p["ticker"])
        last = df["Close"].iloc[-1] if df is not None and len(df) else p["entry_price"]
        positions.append({
            "ticker": p["ticker"], "sector": p["sector"], "entry_date": p["entry_date"],
            "entry": p["entry_price"], "last": float(last), "shares": p["shares"],
            "initial_shares": p["initial_shares"], "stop": p["stop"], "initial_stop": p["initial_stop"],
            "target_t1": p["target_t1"], "t1_done": p["t1_done"], "trail_active": p["trail_active"],
            "bars_held": p["bars_held"], "r_now": (float(last) - p["entry_price"]) / p["r_per_share"],
            "value": float(last) * p["shares"],
            "open_risk": max(0.0, p["entry_price"] - p["stop"]) * p["shares"],
        })
    trades = [{k: t[k] for k in ("ticker", "sector", "entry_date", "exit_date", "entry_price",
                                 "avg_exit_price", "shares", "pnl", "return", "r_multiple",
                                 "exit_reason", "bars_held", "t1_hit")} for t in state["trades"]]
    last = curve[-1] if curve else {}
    return {
        "id": acc["id"], "label": acc["label"], "note": acc["note"],
        "start_capital": state["start_capital"], "halted": state.get("halted"),
        "consecutive_losses": state.get("consecutive_losses", 0),
        "limits": {"max_positions": RISK.max_positions, "caution_max_positions": RISK.caution_max_positions,
                   "max_total_risk": SIM.max_total_risk, "drawdown_halt": SIM.drawdown_halt,
                   "max_consecutive_losses": SIM.max_consecutive_stops},
        "report": rep,
        "last": last,
        "curve": {
            "date": [e["date"] for e in curve],
            "equity": [e["equity"] for e in curve],
            "exposure": [e["exposure"] for e in curve],
            "open_risk": [e["open_risk"] for e in curve],
            "positions": [e["positions"] for e in curve],
            "regime": [e["regime"] for e in curve],
            "spy": [_num(x) for x in spy_on.to_numpy()],
        },
        "positions": positions,
        "orders": state["orders"],
        "trades": trades,
        "events": state["events"][-300:],
    }


def _thin_curve(acc: dict, max_points: int = 1600) -> None:
    """Long replays: keep every k-th day (and the last) so the file stays small."""
    c = acc["curve"]
    n = len(c["date"])
    if n <= max_points:
        return
    k = -(-n // max_points)
    keep = list(range(0, n, k))
    if keep[-1] != n - 1:
        keep.append(n - 1)
    for key in c:
        c[key] = [c[key][i] for i in keep]


def export_scan(scan: dict, data: dict[str, pd.DataFrame], site: Path,
                dp: DetectorParams = DETECTOR) -> dict:
    charts = site / "charts"
    if charts.exists():
        shutil.rmtree(charts)
    charts.mkdir(parents=True)
    asof = pd.Timestamp(scan["asof"])
    out = json.loads(json.dumps(scan, default=float))

    def draw(ticker: str, end: int, breakout: int | None, title: str) -> str | None:
        df = data.get(ticker)
        if df is None:
            return None
        bars = Bars.from_df(df[df.index <= asof])
        pat = find_pattern(bars, end if end >= 0 else len(bars) - 1, dp)
        if pat is None:
            return None
        rel = f"charts/{ticker}.png"
        plot_pattern(bars, pat, site / rel, breakout=breakout, after=0, title=title)
        return rel

    for x in out["signals"]:
        x["chart"] = draw(x["ticker"], x["t"] - 1, x["t"], f"{x['ticker']}  signal {scan['asof']}")
    for w in out["watchlist"][:WATCH_CHARTS]:
        w["chart"] = draw(w["ticker"], -1, None, f"{w['ticker']}  handle forming, {scan['asof']}")
    return out


def write_site(data: dict[str, pd.DataFrame], scan: dict | None = None, site: Path = SITE,
               dp: DetectorParams = DETECTOR) -> list[str]:
    (site / "data").mkdir(parents=True, exist_ok=True)
    (site / ".nojekyll").touch()
    written = []
    index = []
    for acc in ACCOUNTS:
        path = Path(acc["state"])
        if not path.exists():
            continue
        exported = export_account(acc, json.loads(path.read_text()), data)
        _thin_curve(exported)
        (site / "data" / f"{acc['id']}.json").write_text(json.dumps(exported, default=float))
        index.append({"id": acc["id"], "label": acc["label"]})
        written.append(acc["id"])
    (site / "data" / "accounts.json").write_text(json.dumps(index))
    if scan is not None:
        (site / "data" / "scan.json").write_text(json.dumps(export_scan(scan, data, site, dp), default=float))
    return written
