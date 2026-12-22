import json

import numpy as np
import pandas as pd

from cuphandle.portfolio import Position, State
from cuphandle.runner import load_state, run_daily, save_state


def frame(closes, lows=None, start="2026-03-02"):
    c = np.asarray(closes, float)
    lo = np.asarray(lows, float) if lows is not None else c * 0.99
    idx = pd.bdate_range(start, periods=len(c))
    return pd.DataFrame({"Open": c, "High": c * 1.01, "Low": lo, "Close": c, "Volume": 1e6}, index=idx)


def test_missed_days_still_apply_stops(tmp_path):
    spy = frame(np.linspace(400, 420, 30))
    # AAA falls through its 90 stop on day 27, which the bot "missed"
    closes = np.full(30, 100.0)
    lows = closes * 0.99
    lows[27] = 85
    data = {"SPY": spy, "AAA": frame(closes, lows)}
    days = [d.date() for d in spy.index]

    st = State.new(30_000)
    st.cash -= 10 * 100
    st.positions.append(Position(
        ticker="AAA", sector=None, entry_date=str(days[20]), entry_price=100, shares=10,
        initial_shares=10, initial_stop=90, stop=90, r_per_share=10, target_t1=150,
        highest_close=100, fills=[{"date": str(days[20]), "side": "buy", "shares": 10,
                                   "price": 100, "reason": "entry"}]))
    st.last_date = str(days[25])
    path = tmp_path / "portfolio.json"
    save_state(st, path)

    scan = {"asof": str(days[29]), "regime": {"state": "risk-on"}, "data_check": {"ok": True},
            "signals": []}
    run_daily(data, scan, path=path)
    s = load_state(path)
    assert not s.positions
    assert s.trades[0]["exit_date"] == str(days[27])
    assert s.trades[0]["exit_reason"] == "stop"
    assert [e["date"] for e in s.equity_curve] == [str(d) for d in days[26:30]]
    json.dumps(s.to_dict())
