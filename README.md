# Cup & Handle bot (simulation)

A long-only daily bot for US stocks that looks for Cup & Handle breakouts,
following "Cup & Handle bot - Specifikacija v1 (daily, IBKR)". This repo is
the simulation version: Yahoo Finance data, simulated fills, run by
GitHub Actions once a day after the US close.

## Status: phase F0 (detector)

| Piece | File | Spec section |
|---|---|---|
| Parameters (all starting hypotheses) | `cuphandle/config.py` | 3, 4, 5 |
| Cup & Handle detector + breakout signal | `cuphandle/detector.py` | 4, 5 |
| Price / liquidity / history filters | `cuphandle/filters.py` | 3 |
| Yahoo download + parquet cache | `cuphandle/data.py` | 10 |
| Universe (S&P 500 + 400 + 600, with GICS sector) | `cuphandle/universe.py` | 3 |
| Chart of a detection | `cuphandle/charts.py` | F0 |
| Review page (valid / invalid / unsure) | `cuphandle/review.py` | F0 |

Not built yet: market regime (2), RS and market cap filters (3),
earnings calendar (9), position sizing and portfolio limits (7, 8),
simulated execution and exits (5, 6), dashboard, scheduled workflow.

## Usage

```bash
pip install -r requirements.txt
python -m cuphandle universe                 # ticker list -> data/universe.csv
python -m cuphandle update                   # daily prices -> data/prices/ (first run is slow)
python -m cuphandle review --sample 100      # 100 random historical breakouts -> review/index.html
python -m cuphandle scan                     # today's signals + forming handles -> output/
python -m pytest                             # tests on synthetic patterns
```

Open `review/index.html`, mark each detection, then use "Export marks". The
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
- **Prior rise:** left-rim high at least 30% above the lowest close of the
  126 bars before it.

## Known limitation

The universe is today's S&P 1500 list, so historical scans include only
companies that survived. That's fine for checking pattern shapes (F0) but
biases any performance numbers. The F1 backtest needs a point-in-time data
vendor (spec section 10).
