"""Command line entry point.

  python -m cuphandle universe            refresh the S&P 1500 ticker list
  python -m cuphandle update              download / update daily prices
  python -m cuphandle review --sample 100 find historical breakouts, chart a random sample
  python -m cuphandle scan                today's breakout signals and forming handles
"""
from __future__ import annotations

import argparse
import json
import logging
import random
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from dataclasses import fields, replace

from .charts import plot_pattern
from .config import DETECTOR
from .data import load_cached, update_prices
from .detector import Analyzer, Bars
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
    sectors = {}
    if not args.tickers or Path("data/universe.csv").exists():
        universe = load_universe()
        sectors = dict(zip(universe["ticker"], universe["sector"]))
    data = _load(_tickers(args), update=not args.no_update)
    signals, watch = [], []
    last_dates = []
    for t, df in data.items():
        bars = Bars.from_df(df)
        if len(bars) < 2:
            continue
        i = len(bars) - 1
        last_dates.append(bars.dates[i])
        if not passes_liquidity(bars, i):
            continue
        an = Analyzer(bars, _params(args))
        s = an.signal_at(i)
        if s is not None:
            signals.append({"ticker": t, "sector": sectors.get(t), **s.to_dict(bars)})
            continue
        p = an.forming_at(i)
        if p is not None:
            watch.append({"ticker": t, "sector": sectors.get(t),
                          "close": float(bars.close[i]),
                          "to_pivot": float(p.pivot / bars.close[i] - 1),
                          "pattern": p.to_dict(bars)})
    asof = str(pd.Timestamp(max(last_dates)).date()) if last_dates else None
    watch.sort(key=lambda w: w["to_pivot"])
    out = {"asof": asof, "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "signals": signals, "watchlist": watch}
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"scan_{asof}.json"
    path.write_text(json.dumps(out, indent=1))
    print(f"{asof}: {len(signals)} signals, {len(watch)} forming handles -> {path}")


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
    p.add_argument("--no-update", action="store_true")
    p.set_defaults(fn=cmd_scan)

    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    args.fn(args)


if __name__ == "__main__":
    main()
