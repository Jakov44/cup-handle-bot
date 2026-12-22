from datetime import date, timedelta

import pytest

from cuphandle.config import RISK, SIM
from cuphandle.portfolio import Simulator, State
from dataclasses import replace

D0 = date(2026, 3, 2)   # a Monday


def days(n):
    out, d = [], D0
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def bar(o, h, l, c, atr=2.0):
    return {"open": o, "high": h, "low": l, "close": c, "atr": atr}


def signal(ticker="AAA", sector="Tech", close=101.0, pivot=100.0, handle_low=95.0,
           target=112.0, rs=90.0):
    return {
        "ticker": ticker, "sector": sector, "passed": True, "rs": rs,
        "entry_estimate": close, "stop": max(handle_low - 0.5, close * 0.92),
        "limit_price": pivot * 1.05, "pattern": {"pivot": pivot, "handle_depth": 0.05},
        "handle_low": handle_low, "atr14": 2.0, "target_t1": target, "adv20": 1e7,
        "volume_ratio": 2.0,
    }


def scan(signals=(), state="risk-on"):
    return {"regime": {"state": state}, "data_check": {"ok": True}, "signals": list(signals)}


class Market:
    def __init__(self):
        self.p = {}

    def set(self, ticker, d, b):
        self.p[(ticker, d)] = b

    def __call__(self, ticker, d):
        return self.p.get((ticker, d))


def run(path, sig=None, sim=SIM, extra_scans=None):
    """Signal on day 0, then `path` bars for AAA from day 1."""
    ds = days(len(path) + 1)
    m = Market()
    m.set("AAA", ds[0], bar(100, 101.5, 99, 101))
    for d, b in zip(ds[1:], path):
        m.set("AAA", d, b)
    sim_ = Simulator(State.new(30_000), sim)
    sim_.step(ds[0], m, scan([sig or signal()]))
    for i, d in enumerate(ds[1:], 1):
        sim_.step(d, m, (extra_scans or {}).get(i, scan()))
    return sim_


def test_entry_fill_and_initial_stop():
    sim = run([bar(101, 102, 100.5, 101.5)])
    pos = sim.s.positions[0]
    assert pos.entry_price == pytest.approx(101 * (1 + SIM.slippage))
    # stop = max(handle low - 0.25 ATR, entry x 0.92) = max(94.5, 93.0)
    assert pos.stop == pytest.approx(94.5)
    # 0.5% of 30,000 = 150 risk / ~6.65 per share = 22 shares
    assert pos.shares == 22
    assert sim.s.cash < 30_000 - 22 * 101


def test_open_above_limit_is_skipped():
    sim = run([bar(106, 107, 105, 106)])     # limit 105
    assert not sim.s.positions and not sim.s.trades
    assert any("above limit" in e["text"] for e in sim.s.events)


def test_stop_hit_and_gap_through_stop():
    sim = run([bar(101, 102, 100, 101), bar(100, 100.5, 94, 95)])
    t = sim.s.trades[0]
    assert t["exit_reason"] == "stop"
    assert t["avg_exit_price"] == pytest.approx(94.5 * (1 - SIM.slippage))
    assert t["r_multiple"] < -1.0             # costs make it a bit worse than -1R

    sim = run([bar(101, 102, 100, 101), bar(90, 92, 89, 91)])   # opens below the 94.5 stop
    t = sim.s.trades[0]
    assert t["exit_reason"] == "stop (gap)"
    assert t["avg_exit_price"] == pytest.approx(90 * (1 - SIM.slippage))
    assert t["r_multiple"] < -1.5             # gap losses are bigger than 1R


def test_t1_sells_half_then_trailing_stop():
    path = [bar(101, 102, 100, 101.5),
            bar(102, 113, 101.5, 112.5),      # T1 112 hit -> sell 11 of 22
            bar(113, 116, 112.5, 115.5),      # +2R (entry 101.15 + 2 x 6.65 = 114.45) -> trailing
            bar(115, 117, 114, 116.5),
            bar(116, 116.2, 109, 109.5)]      # trailing stop: 116.5 - 3 x 2 = 110.5 -> hit
    sim = run(path)
    t = sim.s.trades[0]
    assert t["t1_hit"] and t["exit_reason"] == "trailing stop"
    sells = [f for f in t["fills"] if f["side"] == "sell"]
    assert sells[0]["shares"] == 11 and sells[0]["price"] == pytest.approx(112)
    assert sells[1]["price"] == pytest.approx(110.5 * (1 - SIM.slippage))
    assert t["r_multiple"] > 1.0


def test_stop_never_moves_before_2r():
    path = [bar(101, 102, 100, 101.5), bar(101.5, 110, 101, 109.5)]   # +1.25R only
    sim = run(path, sim=replace(SIM, t1_enabled=False))
    pos = sim.s.positions[0]
    assert not pos.trail_active and pos.stop == pytest.approx(94.5)


def test_stop_and_t1_in_same_bar_assumes_stop_first():
    sim = run([bar(101, 102, 100, 101), bar(100, 113, 94, 100)])
    t = sim.s.trades[0]
    assert t["exit_reason"] == "stop" and not t["t1_hit"]


def test_time_stop_after_20_flat_days():
    path = [bar(101, 102, 100, 101.5)] * 21
    sim = run(path)
    t = sim.s.trades[0]
    assert t["exit_reason"] == "time stop"
    assert t["bars_held"] == 20


def test_risk_off_tightens_trailing():
    path = [bar(101, 102, 100, 101.5), bar(102, 116, 101.5, 115.5)]
    sims = {}
    for st in ("risk-on", "risk-off"):
        sims[st] = run(path, sim=replace(SIM, t1_enabled=False), extra_scans={2: scan(state=st)})
    on, off = sims["risk-on"].s.positions[0], sims["risk-off"].s.positions[0]
    assert on.stop == pytest.approx(115.5 - 3 * 2.0)
    assert off.stop == pytest.approx(115.5 - 2 * 2.0)


def test_no_orders_in_risk_off_and_duplicates_skipped():
    ds = days(3)
    m = Market()
    for d in ds:
        m.set("AAA", d, bar(101, 102, 100, 101))
    sim = Simulator(State.new(30_000))
    sim.step(ds[0], m, scan([signal()], state="risk-off"))
    assert not sim.s.orders
    sim.step(ds[1], m, scan([signal()]))
    sim.step(ds[2], m, scan([signal()]))       # filled today, so not ordered again
    assert len(sim.s.positions) == 1 and not sim.s.orders


def test_portfolio_limits():
    ds = days(2)
    m = Market()
    sigs = [signal(t, sector="Tech" if i < 3 else f"S{i}") for i, t in enumerate("ABCDEFGH")]
    for s in sigs:
        m.set(s["ticker"], ds[1], bar(101, 102, 100, 101))
    sim = Simulator(State.new(30_000), SIM, replace(RISK, max_new_per_day=10))
    sim.step(ds[0], m, scan(sigs))
    tickers = [o.ticker for o in sim.s.orders]
    # sector limit: only 2 of the 3 Tech names; max 6 positions
    assert tickers[:2] == ["A", "B"] and "C" not in tickers
    assert len(tickers) == 6
    # caution regime: max 3
    sim = Simulator(State.new(30_000), SIM, replace(RISK, max_new_per_day=10))
    sim.step(ds[0], m, scan(sigs, state="caution"))
    assert len(sim.s.orders) == 3
    # default: at most 2 new entries per day
    sim = Simulator(State.new(30_000))
    sim.step(ds[0], m, scan(sigs))
    assert len(sim.s.orders) == 2


def test_drawdown_halt_and_idempotent_step():
    ds = days(3)
    m = Market()
    sim = Simulator(State.new(30_000))
    sim.step(ds[0], m, scan())
    sim.s.cash = 26_000                        # -13% from peak
    sim.step(ds[1], m, scan([signal()]))
    assert sim.s.halted and "drawdown" in sim.s.halted and not sim.s.orders
    n = len(sim.s.equity_curve)
    sim.step(ds[1], m, scan())                 # same day again: no change
    assert len(sim.s.equity_curve) == n


def test_state_roundtrip():
    sim = run([bar(101, 102, 100.5, 101.5)])
    d = sim.s.to_dict()
    import json
    s2 = State.from_dict(json.loads(json.dumps(d)))
    assert s2.positions[0].shares == sim.s.positions[0].shares
    assert s2.to_dict() == d


def test_auto_resume_keeps_replay_trading():
    ds = days(3)
    m = Market()
    for auto in (False, True):
        sim = Simulator(State.new(30_000), auto_resume=auto)
        sim.step(ds[0], m, scan())
        sim.s.cash = 26_000
        sim.step(ds[1], m, scan([signal()]))
        halts = [e for e in sim.s.events if e["kind"] == "halt"]
        assert len(halts) == 1
        assert (sim.s.halted is None) == auto
        assert not sim.s.orders                # the 13% day loss also blocks tonight
        sim.step(ds[2], m, scan([signal()]))
        assert bool(sim.s.orders) == auto      # next day: only the resumed run trades
