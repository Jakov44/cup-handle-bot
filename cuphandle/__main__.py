"""Command line entry point.

  python -m cuphandle universe            refresh the S&P 1500 ticker list
  python -m cuphandle update              download / update daily prices
  python -m cuphandle review --sample 100 find historical breakouts, chart a random sample
  python -m cuphandle scan                today's breakout signals and forming handles
  python -m cuphandle daily               update + scan + one simulated trading day
  python -m cuphandle replay --start ...  historical simulation with the same engine
  python -m cuphandle unhalt              clear a drawdown / losing-streak halt after review
  python -m cuphandle dashboard           rebuild the dashboard data in docs/
"""
from __future__ import annotations

import argparse
import json
import logging
import random
import sys
from pathlib import Path

from dataclasses import fields, replace

import pandas as pd

from .charts import plot_pattern
from .config import DETECTOR
from .data import load_cached, update_prices
from .detector import Analyzer, Bars, find_pattern
from .filters import passes_liquidity
from .review import write_review
from .universe import load_universe

log = logging.getLogger("cuphandle")


def _tickers(args) -> list[str]:
    if args.tickers:
        return [t.strip().upper() for t in args.tickers.split(",")]
    tickers = load_universe()["ticker"].tolist()
    return tickers[: args.limit] if args.limit else tickers


def _params(args):
    """Detector parameters with --set overrides, e.g. --set u_min_frac=0.1"""
    over = {}
    types = {f.name: type(getattr(DETECTOR, f.name)) for f in fields(DETECTOR)}
    for item in args.set or []:
        k, v = item.split("=", 1)
        if k not in types:
            raise SystemExit(f"unknown detector parameter: {k}")
        over[k] = tuple(float(x) for x in v.split(",")) if types[k] is tuple else types[k](v)
    return replace(DETECTOR, **over)


def _load(tickers: list[str], update: bool) -> dict[str, pd.DataFrame]:
    if update:
        return update_prices(tickers)
    out = {}
    for t in tickers:
        df = load_cached(t)
        if df is not None:
            out[t] = df
    return out


def cmd_universe(args):
    df = load_universe(refresh=True)
    print(f"{len(df)} tickers saved to data/universe.csv")
    print(df.groupby("index").size().to_string())


def cmd_update(args):
    data = update_prices(_tickers(args))
    print(f"prices up to date for {len(data)} tickers")


def cmd_review(args):
    dp = _params(args)
    data = _load(_tickers(args), update=not args.no_update)
    found = []
    for i, (t, df) in enumerate(data.items(), 1):
        bars = Bars.from_df(df)
        start = max(0, len(bars) - int(args.years * 252))
        for s in Analyzer(bars, dp).all_signals(start):
            if passes_liquidity(bars, s.t):
                found.append((t, bars, s))
        if i % 100 == 0:
            log.info("%d/%d tickers scanned, %d breakouts so far", i, len(data), len(found))
    print(f"{len(found)} historical breakouts in {len(data)} tickers")
    if not found:
        return
    random.Random(args.seed).shuffle(found)
    sample = sorted(found[: args.sample], key=lambda x: (x[0], x[2].t))

    out_dir = Path(args.out)
    items = []
    for n, (t, bars, s) in enumerate(sample, 1):
        sd = s.to_dict(bars)
        rel = f"charts/{t}_{sd['date']}.png"
        plot_pattern(bars, s.pattern, out_dir / rel, breakout=s.t, after=args.after,
                     title=f"{t}  breakout {sd['date']}  pivot {s.pattern.pivot:.2f}")
        items.append({"id": f"{t}_{sd['date']}", "n": n, "ticker": t, "chart": rel, "signal": sd})
    page = write_review(items, out_dir, run_id=f"seed{args.seed}")
    print(f"review page: {page}")


def cmd_scan(args):
    scan, _ = _scan(args)
    print(_summary(scan))


def _summary(scan):
    from .scanner import summary
    return summary(scan)


def _scan(args):
    from . import fundamentals
    from .config import SCAN
    from .scanner import run_scan

    universe = load_universe() if (not args.tickers or Path("data/universe.csv").exists()) else None
    sectors = dict(zip(universe["ticker"], universe["sector"])) if universe is not None else {}
    tickers = _tickers(args)
    if SCAN.regime_ticker not in tickers:
        tickers.append(SCAN.regime_ticker)
    data = _load(tickers, update=not args.no_update)
    scan = run_scan(data, sectors, asof=args.asof, dp=_params(args),
                    fundamentals=None if args.no_fundamentals else fundamentals.get)
    from . import data as datamod
    scan["data_check"]["rebuilt_from_hourly"] = [list(r) for r in datamod.REPAIRS]
    args._sectors = sectors

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    for x in scan["signals"]:
        bars = Bars.from_df(data[x["ticker"]][data[x["ticker"]].index <= pd.Timestamp(scan["asof"])])
        rel = f"charts/{x['ticker']}_{scan['asof']}.png"
        pat = find_pattern(bars, x["t"] - 1, _params(args))
        plot_pattern(bars, pat, out_dir / rel, breakout=x["t"], after=0,
                     title=f"{x['ticker']}  signal {scan['asof']}  pivot {pat.pivot:.2f}")
        x["chart"] = rel
    text = json.dumps(scan, indent=1, default=float)
    (out_dir / f"scan_{scan['asof']}.json").write_text(text)
    if not args.asof:
        (out_dir / "latest.json").write_text(text)
    return scan, data


def cmd_daily(args):
    from . import fundamentals
    from .runner import run_daily
    from .stats import format_report, report

    from .calendar import last_complete_session
    from .scanner import run_scan

    args.asof = None
    scan, data = _scan(args)
    print(_summary(scan))
    rebuilt = scan["data_check"].get("rebuilt_from_hourly") or []
    if rebuilt:
        days = sorted({d for _, d in rebuilt})
        print(f"Note: {len(rebuilt)} daily bars were missing at Yahoo and were rebuilt from hourly "
              f"data ({', '.join(days)}). Volume on those days is understated.")
    expected = str(last_complete_session())
    if scan["asof"] != expected and not args.no_update:
        # Yahoo has no prices yet for the last finished session: simulate nothing
        # and fail the run, so GitHub reports it and the backup run tries again
        print(f"ERROR: no prices for the {expected} session yet (latest is {scan['asof']}); "
              "nothing simulated.")
        sys.exit(1)

    def scan_fn(day):
        s = run_scan(data, args._sectors, asof=str(day), dp=_params(args),
                     fundamentals=None if args.no_fundamentals else fundamentals.get)
        print(f"caught up {day}: {len(s['signals'])} signals")
        return s

    state = run_daily(data, scan, None if args.no_fundamentals else fundamentals.get, scan_fn=scan_fn)
    today = [e for e in state.events if e["date"] == scan["asof"]]
    print(f"\nSimulation {scan['asof']}: equity {state.equity_curve[-1]['equity']:,.2f}, "
          f"cash {state.cash:,.2f}, {len(state.positions)} positions, {len(state.orders)} orders")
    for e in today:
        print(f"  {e['kind']:9s} {e['ticker'] or '':6s} {e['text']}")
    if state.halted:
        print(f"  HALTED: {state.halted}")
    print(format_report(report(state.to_dict(), data["SPY"]["Close"])))
    from .dashboard import write_site
    write_site(data, scan, dp=_params(args))
    print("dashboard data written to docs/")


def cmd_dashboard(args):
    from .dashboard import write_site
    data = _load(_tickers(args) + ["SPY"], update=False)
    latest = Path("output/latest.json")
    scan = json.loads(latest.read_text()) if latest.exists() else None
    print("accounts:", ", ".join(write_site(data, scan, dp=_params(args))))


def cmd_replay(args):
    from .runner import replay, save_state
    from .stats import format_report, report

    universe = load_universe()
    sectors = dict(zip(universe["ticker"], universe["sector"]))
    tickers = _tickers(args) + ["SPY"]
    data = _load(tickers, update=False)
    state = replay(data, sectors, args.start, args.end, dp=_params(args))
    out = Path(args.out)
    save_state(state, out / "portfolio.json")
    rep = report(state.to_dict(), data["SPY"]["Close"])
    (out / "report.json").write_text(json.dumps(rep, indent=1))
    print(format_report(rep))


def cmd_unhalt(args):
    from .runner import load_state, save_state
    state = load_state()
    if state is None or not state.halted:
        print("not halted")
        return
    from .portfolio import Simulator
    print(f"clearing: {state.halted}")
    Simulator(state).resume(state.equity_curve[-1]["equity"] if state.equity_curve else state.cash)
    save_state(state)


def main():
    ap = argparse.ArgumentParser(prog="cuphandle")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--tickers", help="comma-separated list instead of the universe")
        p.add_argument("--limit", type=int, help="only the first N universe tickers")
        p.add_argument("--set", action="append", metavar="PARAM=VALUE",
                       help="override a detector parameter from config.py (repeatable)")

    sub.add_parser("universe").set_defaults(fn=cmd_universe)
    p = sub.add_parser("update"); common(p); p.set_defaults(fn=cmd_update)
    p = sub.add_parser("review"); common(p)
    p.add_argument("--sample", type=int, default=100)
    p.add_argument("--years", type=float, default=15)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--after", type=int, default=40, help="bars to show after the breakout")
    p.add_argument("--out", default="review")
    p.add_argument("--no-update", action="store_true")
    p.set_defaults(fn=cmd_review)
    p = sub.add_parser("scan"); common(p)
    p.add_argument("--out", default="output")
    p.add_argument("--asof", help="scan as of a past date (YYYY-MM-DD)")
    p.add_argument("--no-fundamentals", action="store_true", help="skip market cap / earnings lookups")
    p.add_argument("--no-update", action="store_true")
    p.set_defaults(fn=cmd_scan)

    p = sub.add_parser("daily"); common(p)
    p.add_argument("--out", default="output")
    p.add_argument("--no-update", action="store_true")
    p.add_argument("--no-fundamentals", action="store_true")
    p.set_defaults(fn=cmd_daily)
    p = sub.add_parser("replay"); common(p)
    p.add_argument("--start", required=True)
    p.add_argument("--end")
    p.add_argument("--out", default="output/replay")
    p.set_defaults(fn=cmd_replay)
    sub.add_parser("unhalt").set_defaults(fn=cmd_unhalt)
    p = sub.add_parser("dashboard"); common(p)
    p.set_defaults(fn=cmd_dashboard)

    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    args.fn(args)


if __name__ == "__main__":
    main()
