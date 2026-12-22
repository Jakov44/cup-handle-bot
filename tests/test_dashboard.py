import json

import numpy as np
import pandas as pd

from cuphandle.dashboard import _thin_curve, export_account
from test_portfolio import run, bar


def test_export_account_shapes():
    sim = run([bar(101, 102, 100.5, 101.5), bar(101.5, 102, 94, 95)])   # one stopped-out trade
    state = json.loads(json.dumps(sim.s.to_dict()))
    idx = pd.to_datetime([e["date"] for e in state["equity_curve"]])
    data = {"SPY": pd.DataFrame({"Close": np.linspace(400, 404, len(idx))}, index=idx),
            "AAA": pd.DataFrame({"Close": [101.0, 95.0][:len(idx)]}, index=idx[:2])}
    acc = {"id": "t", "label": "Test", "note": ""}
    out = export_account(acc, state, data)
    assert out["report"]["trades"] == 1
    assert len(out["curve"]["date"]) == len(out["curve"]["spy"]) == len(state["equity_curve"])
    assert out["trades"][0]["exit_reason"] == "stop"
    json.dumps(out)


def test_thin_curve_keeps_last_point():
    n = 5000
    acc = {"curve": {"date": list(range(n)), "equity": list(range(n))}}
    _thin_curve(acc, 1000)
    assert len(acc["curve"]["date"]) <= 1001 and acc["curve"]["date"][-1] == n - 1
