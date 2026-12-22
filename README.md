# Cup & Handle bot (simulation)

A long-only daily bot for US stocks that looks for Cup & Handle breakouts,
following "Cup & Handle bot - Specifikacija v1 (daily, IBKR)". This repo is
the simulation version: Yahoo Finance data, simulated fills, run by
GitHub Actions once a day after the US close.

## Status: phase F2 (scanner, no trading)

| Piece | File | Spec section |
|---|---|---|
| Parameters (all starting hypotheses) | `cuphandle/config.py` | 2-8 |
| Cup & Handle detector + breakout signal | `cuphandle/detector.py` | 4, 5 |
| Market regime (SPY), breadth, relative strength | `cuphandle/regime.py` | 2, 3 |
| Price / liquidity / history filters | `cuphandle/filters.py` | 3 |
| Market cap + next earnings date (candidates only, cached) | `cuphandle/fundamentals.py` | 3, 9 |
| Initial stop and position size | `cuphandle/sizing.py` | 6, 7 |
| Daily scan: checks, ranking, actions, report | `cuphandle/scanner.py` | 5, 8, 11 |
| Yahoo download + parquet cache | `cuphandle/data.py` | 10 |
| Universe (S&P 500 + 400 + 600, with GICS sector) | `cuphandle/universe.py` | 3 |
| Chart of a detection; F0 review page | `cuphandle/charts.py`, `cuphandle/review.py` | F0 |
| Daily run on GitHub Actions (22:30 UTC, Mon-Fri) | `.github/workflows/daily-scan.yml` | 11 |

Each scan writes `output/scan_<date>.json` and `output/latest.json`: the
data check, the regime, every breakout signal with each filter's verdict
(`checks`), its stop, T1 target, size and action (`buy`, `blocked: ...`,
`skip: ...`), and a watchlist of cups whose handle is still forming.
An unknown market cap or earnings date blocks the trade.

Not built yet: simulated portfolio, fills and exits (5, 6), portfolio-level
limits that need open positions (sector, total risk, drawdown, losing
streaks: 8), dashboard.

## Usage

```bash
pip install -r requirements.txt
python -m cuphandle universe                 # ticker list -> data/universe.csv
python -m cuphandle update                   # daily prices -> data/prices/ (first run is slow)
python -m cuphandle review --sample 100      # 100 random historical breakouts -> review/index.html
python -m cuphandle scan                     # today's signals + forming handles -> output/
python -m cuphandle scan --asof 2023-02-17   # scan as of a past date
python -m cuphandle scan --set u_min_frac=0  # override any detector parameter
python -m pytest                             # tests on synthetic patterns
```

Open `review/index.html` (or the review artifact), mark each detection. The
F0 criterion is roughly 90% of detections judged valid patterns.

## Detector choices the spec leaves open

These are checked during the F0 review and may change:

- **Right rim / pivot:** the highest high in the last 20 bars. If a higher high
  (more than 1% above) exists between the cup bottom and that bar, the real
  handle would be longer than 20 bars, so the pattern is rejected.
- **Left rim:** a local high (highest within +/- 5 bars) that nothing between
  it and the cup bottom exceeds. If several qualify, the highest one wins,
  so a cup nested inside a bigger cup is ignored (v1 rule).
- **Handle in the upper half:** handle low above the midpoint between the cup
  bottom and the left rim.
- **Handle volume:** average handle volume below the 50-day average ending on
  the last handle bar.
- **Right rim at most 5% above the left rim** (`right_rim_max`). Not in the
  spec; added because staircases passed as cups.
- **Cup bottom = lowest close**, so a one-day spike low does not define the
  cup's depth.
- **Prior rise:** left-rim high at least 30% above the lowest close of the
  126 bars before it.

## Known limitation

The universe is today's S&P 1500 list, so historical scans include only
companies that survived. That's fine for checking pattern shapes (F0) but
biases any performance numbers. The F1 backtest needs a point-in-time data
vendor (spec section 10).

Other simplifications:

- "Trading days" until earnings counts weekdays and ignores US holidays,
  which errs toward blocking.
- The entry price in the scan is the signal day's close, as an estimate.
  The real fill is the next day's open, up to the limit (pivot x 1.05).
  A signal whose close is already above the limit is marked `extended`.
