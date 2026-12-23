# Cup & Handle bot (simulation)

A long-only daily bot for US stocks that looks for Cup & Handle breakouts,
following "Cup & Handle bot - Specifikacija v1 (daily, IBKR)". This repo is
the simulation version: Yahoo Finance data, simulated fills, run by
GitHub Actions once a day after the US close.

## Dashboard

**https://jakov44.github.io/cup-handle-bot/** (GitHub Pages, from the `docs/`
folder of `main`). The daily job rewrites `docs/data/` after each run:

- account value against SPY (or alone), drawdown
- open positions, orders for the next open, the risk limits in use
- the latest scan: regime, signals with each filter's verdict, watchlist with charts
- trade results in R, return by year, the spec's section 10 pass criteria
- closed trades and the event log

The account selector switches between the live simulation and two historical
replays (rebuilt on Mondays): the spec's values, and the U-shape rule switched off.

## Status: simulation running (phase F2/F3 on Yahoo data)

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
| Simulated portfolio: fills, stops, T1, trailing, time stop, limits | `cuphandle/portfolio.py` | 5-8, 10 |
| Live daily step and historical replay | `cuphandle/runner.py` | 10, 11 |
| Performance report | `cuphandle/stats.py` | 10 |
| Dashboard data export; the page itself | `cuphandle/dashboard.py`, `docs/index.html` | - |
| Daily run on GitHub Actions (22:30 UTC, Mon-Fri) | `.github/workflows/daily-scan.yml` | 11 |

Each scan writes `output/scan_<date>.json` and `output/latest.json`: the
data check, the regime, every breakout signal with each filter's verdict
(`checks`), its stop, T1 target, size and action (`buy`, `blocked: ...`,
`skip: ...`), and a watchlist of cups whose handle is still forming.
An unknown market cap or earnings date blocks the trade.

The simulated account ($30,000) lives in `output/portfolio.json`: cash,
open positions, tomorrow's orders, closed trades, the equity curve and an
event log. Each evening the job fills yesterday's orders at today's open,
runs the exits, and places new orders within the portfolio limits. If a run
is missed, the next one replays the missed days for exits (no new orders).

Data checks against the NYSE calendar (`cuphandle/calendar.py`): the bar of a
session that is still open is dropped, and a finished session missing from
Yahoo's daily data is rebuilt from its hourly bars (Yahoo skipped Dec 22, 2026
for every stock). Rebuilt bars have close-to-official prices but understated
volume, so a breakout on such a day may be missed. If the last finished
session has no prices at all, the run fails without simulating anything, and
the backup run at 04:13 UTC tries again. Missed sessions are replayed in
order, each with its own scan.

A drawdown of 12% or 6 losing trades in a row halts new entries until
someone reviews the system and runs `python -m cuphandle unhalt`.

Not built yet: alerts (Telegram or e-mail).

## Usage

```bash
pip install -r requirements.txt
python -m cuphandle universe                 # ticker list -> data/universe.csv
python -m cuphandle update                   # daily prices -> data/prices/ (first run is slow)
python -m cuphandle review --sample 100      # 100 random historical breakouts -> review/index.html
python -m cuphandle scan                     # today's signals + forming handles -> output/
python -m cuphandle scan --asof 2023-02-17   # scan as of a past date
python -m cuphandle scan --set u_min_frac=0  # override any detector parameter
python -m cuphandle daily                    # update + scan + one simulated day
python -m cuphandle replay --start 2012-01-01  # history through the same engine -> output/replay/
python -m cuphandle unhalt                   # clear a halt after a manual review
python -m cuphandle dashboard                # rebuild docs/data from the saved state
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

## Simulation model

- Entry: next day's open plus 0.15% slippage, never above the limit (pivot x 1.05);
  an open above the limit skips the trade.
- Shares and the initial stop are computed at the fill price.
- Stop: a gap below the stop fills at the open; otherwise at the stop, minus slippage.
  If the stop and T1 are both inside one day's range, the stop is assumed to come first.
- T1 sells half; trailing starts once the highest close reaches +2R.
- Commissions: IBKR fixed pricing ($0.005 per share, $1 minimum, 1% maximum).
- Open risk for the 3% limit = sum of max(0, entry - stop) x shares.
- The replay treats market cap and earnings as passed (past values are unknown)
  and clears halts at once, so it keeps trading. With today's index lists it
  has survivorship bias: it checks the engine, it is not the F1 backtest.

Other simplifications:

- "Trading days" until earnings are NYSE sessions (weekdays beyond the
  calendar's one-year range).
- The entry price in the scan is the signal day's close, as an estimate.
  The real fill is the next day's open, up to the limit (pivot x 1.05).
  A signal whose close is already above the limit is marked `extended`.
