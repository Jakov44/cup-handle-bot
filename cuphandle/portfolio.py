"""Simulated portfolio: fills, stops, exits and portfolio limits (spec sections 5-8, 10).

One call of `Simulator.step(day, prices, scan)` processes one trading day, in this order:

  1. at the open:  fill yesterday's orders (limit = pivot x 1.05, else skipped);
                   time-stop exits flagged yesterday
  2. during the day: stops (a gap below the stop fills at the open), then the
                   T1 target. If both are inside the same bar, the stop is assumed
                   to come first (pessimistic).
  3. after the close: earnings reduction, trailing stop, time stop flag
  4. mark to market, risk state (daily/weekly loss, drawdown, losing streak)
  5. new orders for tomorrow from tonight's scan, within the portfolio limits

The same engine runs the live daily simulation and the historical replay.

Choices the spec leaves open:
  * Shares and the initial stop are computed at the fill price, using the
    previous close's equity. (A live bot has to size before the open; the
    live version will need its own rule.)
  * "Open risk" for the 3% limit = sum of max(0, entry - stop) x shares.
  * "+2R reached" and "+0.5R reached" use the highest close since entry.
  * A losing streak counts trades that close at a loss; a winning trade resets it.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Callable

from .config import RISK, SIM, RiskParams, SimParams
from .regime import CAUTION, RISK_OFF
from .scanner import trading_days_until
from .sizing import initial_stop, position_size

PriceFn = Callable[[str, date], "dict | None"]   # -> {"open","high","low","close","atr"}


@dataclass
class Order:
    ticker: str
    sector: str | None
    signal_date: str
    limit_price: float
    pivot: float
    handle_low: float
    atr14: float
    target_t1: float
    adv20: float
    risk_frac: float
    rs: float | None = None


@dataclass
class Position:
    ticker: str
    sector: str | None
    entry_date: str
    entry_price: float
    shares: int
    initial_shares: int
    initial_stop: float
    stop: float
    r_per_share: float
    target_t1: float
    highest_close: float
    signal_date: str = ""
    t1_done: bool = False
    trail_active: bool = False
    bars_held: int = 0
    time_exit_pending: bool = False
    earnings_reduced_for: str | None = None
    realized: float = 0.0          # P&L of partial exits so far, after costs
    commissions: float = 0.0
    fills: list = field(default_factory=list)

    @property
    def open_risk(self) -> float:
        return max(0.0, self.entry_price - self.stop) * self.shares


@dataclass
class State:
    start_capital: float
    cash: float
    positions: list = field(default_factory=list)
    orders: list = field(default_factory=list)
    trades: list = field(default_factory=list)
    equity_curve: list = field(default_factory=list)
    events: list = field(default_factory=list)
    peak_equity: float = 0.0
    consecutive_losses: int = 0
    halted: str | None = None          # set by the drawdown / losing-streak limits or by hand
    no_entries_week: str | None = None  # ISO week blocked by the weekly loss limit
    last_date: str | None = None
    last_regime: str | None = None

    @classmethod
    def new(cls, capital: float = RISK.capital) -> "State":
        return cls(start_capital=capital, cash=capital, peak_equity=capital)

    def to_dict(self) -> dict:
        d = asdict(self)
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "State":
        d = dict(d)
        d["positions"] = [Position(**p) for p in d.get("positions", [])]
        d["orders"] = [Order(**o) for o in d.get("orders", [])]
        return cls(**d)


def iso_week(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


class Simulator:
    def __init__(self, state: State, sim: SimParams = SIM, risk: RiskParams = RISK,
                 auto_resume: bool = False):
        """`auto_resume`: a halt is logged and cleared at once, as if reviewed (replay only)."""
        self.s, self.p, self.r = state, sim, risk
        self.auto_resume = auto_resume

    def resume(self, eq: float) -> None:
        """What a manual review does: clear the halt and restart the drawdown and streak counts."""
        self.s.halted = None
        self.s.consecutive_losses = 0
        self.s.peak_equity = eq

    # ------------------------------------------------------------ helpers
    def commission(self, shares: int, price: float) -> float:
        if shares <= 0:
            return 0.0
        c = max(self.p.commission_min, shares * self.p.commission_per_share)
        return min(c, self.p.commission_max_frac * shares * price)

    def equity(self, closes: dict[str, float]) -> float:
        return self.s.cash + sum(p.shares * closes.get(p.ticker, p.entry_price)
                                 for p in self.s.positions)

    def last_equity(self) -> float:
        return self.s.equity_curve[-1]["equity"] if self.s.equity_curve else self.s.cash

    def open_risk(self) -> float:
        return sum(p.open_risk for p in self.s.positions)

    def log(self, day: date, kind: str, ticker: str | None, text: str, **extra):
        self.s.events.append({"date": str(day), "kind": kind, "ticker": ticker, "text": text, **extra})

    def _sell(self, day: date, pos: Position, shares: int, price: float, reason: str) -> None:
        shares = min(shares, pos.shares)
        if shares <= 0:
            return
        fee = self.commission(shares, price)
        pnl = shares * (price - pos.entry_price) - fee
        self.s.cash += shares * price - fee
        pos.shares -= shares
        pos.realized += pnl
        pos.commissions += fee
        pos.fills.append({"date": str(day), "side": "sell", "shares": shares,
                          "price": round(price, 4), "reason": reason})
        self.log(day, "sell", pos.ticker, f"sold {shares} at {price:.2f} ({reason})",
                 shares=shares, price=price, reason=reason)
        if pos.shares == 0:
            self._close(day, pos, reason)

    def _close(self, day: date, pos: Position, reason: str) -> None:
        self.s.positions.remove(pos)
        risk_amount = pos.r_per_share * pos.initial_shares
        sold = [f for f in pos.fills if f["side"] == "sell"]
        avg_exit = sum(f["shares"] * f["price"] for f in sold) / sum(f["shares"] for f in sold)
        trade = {
            "ticker": pos.ticker, "sector": pos.sector, "signal_date": pos.signal_date,
            "entry_date": pos.entry_date, "exit_date": str(day),
            "entry_price": pos.entry_price, "avg_exit_price": avg_exit,
            "shares": pos.initial_shares, "initial_stop": pos.initial_stop,
            "pnl": pos.realized, "return": pos.realized / (pos.entry_price * pos.initial_shares),
            "r_multiple": pos.realized / risk_amount if risk_amount else 0.0,
            "exit_reason": reason, "bars_held": pos.bars_held, "t1_hit": pos.t1_done,
            "commissions": pos.commissions, "fills": pos.fills,
        }
        self.s.trades.append(trade)
        self.s.consecutive_losses = self.s.consecutive_losses + 1 if trade["pnl"] < 0 else 0
        self.log(day, "close", pos.ticker,
                 f"closed: {trade['r_multiple']:+.2f}R, {trade['pnl']:+.2f} ({reason})",
                 r=trade["r_multiple"], pnl=trade["pnl"])

    # ------------------------------------------------------------ the day
    def step(self, day: date, prices: PriceFn, scan: dict | None,
             earnings: dict[str, str | None] | None = None) -> None:
        if self.s.last_date and str(day) <= self.s.last_date:
            return                                    # already processed (idempotent)
        bars = {}
        for t in {p.ticker for p in self.s.positions} | {o.ticker for o in self.s.orders}:
            b = prices(t, day)
            if b is not None:
                bars[t] = b
        prev_equity = self.last_equity()

        self._fill_orders(day, bars, prev_equity)
        for pos in list(self.s.positions):
            if pos.ticker in bars:
                self._intraday(day, pos, bars[pos.ticker])
        regime_state = (scan or {}).get("regime", {}).get("state") or self.s.last_regime
        for pos in list(self.s.positions):
            if pos.ticker in bars:
                self._after_close(day, pos, bars[pos.ticker], regime_state, (earnings or {}).get(pos.ticker))

        closes = {t: b["close"] for t, b in bars.items()}
        eq = self.equity(closes)
        self._risk_state(day, eq, prev_equity)
        exposure = sum(p.shares * closes.get(p.ticker, p.entry_price) for p in self.s.positions)
        self.s.equity_curve.append({
            "date": str(day), "equity": round(eq, 2), "cash": round(self.s.cash, 2),
            "exposure": round(exposure, 2), "open_risk": round(self.open_risk(), 2),
            "positions": len(self.s.positions), "regime": regime_state,
        })
        self.s.orders = []
        if scan is not None:
            self._new_orders(day, scan, eq)
        self.s.last_date = str(day)
        self.s.last_regime = regime_state

    def _fill_orders(self, day: date, bars: dict, equity: float) -> None:
        for o in self.s.orders:
            b = bars.get(o.ticker)
            if b is None:
                self.log(day, "skip", o.ticker, "no price data: order expired")
                continue
            if b["open"] > o.limit_price:
                self.log(day, "skip", o.ticker,
                         f"opened {b['open']:.2f} above limit {o.limit_price:.2f}: skipped (extension rule)")
                continue
            fill = min(b["open"] * (1 + self.p.slippage), o.limit_price)
            stop = initial_stop(fill, o.handle_low, o.atr14, self.r)
            size = position_size(equity, o.risk_frac, fill, stop, o.adv20, self.r)
            shares = size["shares"]
            # enforce the limits again at the real fill price
            risk_room = self.p.max_total_risk * equity - self.open_risk()
            shares = min(shares, math.floor(max(0.0, risk_room) / (fill - stop)))
            while shares > 0 and shares * fill + self.commission(shares, fill) > self.s.cash:
                shares -= 1
            if shares <= 0:
                self.log(day, "skip", o.ticker, "no room left (cash or total risk): skipped")
                continue
            fee = self.commission(shares, fill)
            self.s.cash -= shares * fill + fee
            pos = Position(
                ticker=o.ticker, sector=o.sector, entry_date=str(day), entry_price=fill,
                shares=shares, initial_shares=shares, initial_stop=stop, stop=stop,
                r_per_share=fill - stop, target_t1=o.target_t1, highest_close=fill,
                signal_date=o.signal_date, realized=-fee, commissions=fee,
                fills=[{"date": str(day), "side": "buy", "shares": shares,
                        "price": round(fill, 4), "reason": "entry"}],
            )
            self.s.positions.append(pos)
            self.log(day, "buy", o.ticker,
                     f"bought {shares} at {fill:.2f}, stop {stop:.2f}, T1 {o.target_t1:.2f}",
                     shares=shares, price=fill, stop=stop)

    def _stop_reason(self, pos: Position) -> str:
        return "trailing stop" if pos.trail_active and pos.stop > pos.initial_stop else "stop"

    def _intraday(self, day: date, pos: Position, b: dict) -> None:
        slip = self.p.slippage
        if pos.time_exit_pending:
            self._sell(day, pos, pos.shares, b["open"] * (1 - slip), "time stop")
            return
        if b["open"] <= pos.stop:                     # gap through the stop
            self._sell(day, pos, pos.shares, b["open"] * (1 - slip), self._stop_reason(pos) + " (gap)")
            return
        t1_ready = self.p.t1_enabled and not pos.t1_done
        if t1_ready and b["open"] >= pos.target_t1:   # gap above T1: the limit fills at the open
            self._take_t1(day, pos, b["open"])
            t1_ready = False
        if b["low"] <= pos.stop:                      # stop before T1 when both are in the bar
            self._sell(day, pos, pos.shares, pos.stop * (1 - slip), self._stop_reason(pos))
            return
        if t1_ready and b["high"] >= pos.target_t1:
            self._take_t1(day, pos, pos.target_t1)

    def _take_t1(self, day: date, pos: Position, price: float) -> None:
        pos.t1_done = True
        n = math.floor(pos.initial_shares * self.p.t1_fraction)
        if n > 0 and pos.shares > n:
            self._sell(day, pos, n, price, "target T1")

    def _after_close(self, day: date, pos: Position, b: dict, regime_state: str | None,
                     next_earnings: str | None) -> None:
        if (self.p.earnings_reduce and next_earnings and pos.earnings_reduced_for != next_earnings
                and trading_days_until(day, date.fromisoformat(next_earnings)) == 1):
            pos.earnings_reduced_for = next_earnings
            self._sell(day, pos, pos.shares // 2, b["close"] * (1 - self.p.slippage),
                       f"earnings {next_earnings}: halved")
            if pos not in self.s.positions:
                return
        pos.bars_held += 1
        pos.highest_close = max(pos.highest_close, b["close"])
        if not pos.trail_active and pos.highest_close >= pos.entry_price + self.p.trail_after_r * pos.r_per_share:
            pos.trail_active = True
            self.log(day, "trail", pos.ticker, "+2R reached: trailing stop active")
        if pos.trail_active and b.get("atr") == b.get("atr"):     # skip NaN ATR
            mult = self.p.trail_atr_risk_off if regime_state == RISK_OFF else self.p.trail_atr
            new_stop = pos.highest_close - mult * b["atr"]
            if new_stop > pos.stop:
                pos.stop = new_stop
        if (self.p.time_stop_enabled and not pos.time_exit_pending
                and pos.bars_held >= self.p.time_stop_bars
                and pos.highest_close < pos.entry_price + self.p.time_stop_r * pos.r_per_share):
            pos.time_exit_pending = True
            self.log(day, "time", pos.ticker, "20 days without +0.5R: exit at next open")

    def _risk_state(self, day: date, eq: float, prev_eq: float) -> None:
        s, p = self.s, self.p
        s.peak_equity = max(s.peak_equity, eq)
        dd = 1 - eq / s.peak_equity if s.peak_equity else 0.0
        if s.halted is None and dd >= p.drawdown_halt:
            s.halted = f"drawdown {dd:.1%} from peak (limit {p.drawdown_halt:.0%}): manual review"
            self.log(day, "halt", None, s.halted)
        if s.halted is None and s.consecutive_losses >= p.max_consecutive_stops:
            s.halted = f"{s.consecutive_losses} losing trades in a row: manual review"
            self.log(day, "halt", None, s.halted)
        if s.halted and self.auto_resume:
            self.resume(eq)
        # weekly loss: compare with the last close of the previous ISO week
        week = iso_week(day)
        prev_week_eq = next((e["equity"] for e in reversed(s.equity_curve)
                             if iso_week(date.fromisoformat(e["date"])) != week), None)
        if prev_week_eq and eq / prev_week_eq - 1 < -p.weekly_loss_block and s.no_entries_week != week:
            s.no_entries_week = week
            self.log(day, "block", None, f"week loss {eq / prev_week_eq - 1:.1%}: no new entries this week")
        self._day_loss = prev_eq and eq / prev_eq - 1 < -p.daily_loss_block

    def risk_per_trade(self, regime_state: str, eq: float) -> float:
        r = self.r.risk_caution if regime_state == CAUTION else self.r.risk_on
        dd = 1 - eq / self.s.peak_equity if self.s.peak_equity else 0.0
        if dd >= self.p.drawdown_reduce:
            r = min(r, self.p.reduced_risk)
        return r

    def _new_orders(self, day: date, scan: dict, eq: float) -> None:
        s, p, r = self.s, self.p, self.r
        regime_state = scan.get("regime", {}).get("state")
        reason = None
        if s.halted:
            reason = f"halted: {s.halted}"
        elif regime_state == RISK_OFF:
            reason = "regime risk-off"
        elif getattr(self, "_day_loss", False):
            reason = "day loss above 2%"
        elif s.no_entries_week == iso_week(day):
            reason = "week loss above 3%"
        elif not scan.get("data_check", {}).get("ok", True):
            reason = "scan data incomplete"
        candidates = [x for x in scan.get("signals", []) if x.get("passed")]
        if reason:
            if candidates:
                self.log(day, "no-orders", None, f"{len(candidates)} signal(s) not taken: {reason}")
            return
        max_pos = r.caution_max_positions if regime_state == CAUTION else r.max_positions
        risk_frac = self.risk_per_trade(regime_state, eq)
        held = {q.ticker for q in s.positions}
        n_pos = len(s.positions)
        risk_used = self.open_risk()
        by_sector: dict[str | None, list[float]] = {}
        for q in s.positions:
            by_sector.setdefault(q.sector, []).append(q.shares * q.entry_price)
        placed = 0
        for x in candidates:
            t = x["ticker"]
            why = None
            est_size = position_size(eq, risk_frac, x["entry_estimate"], x["stop"], x["adv20"], r)
            est_value = est_size["shares"] * x["entry_estimate"]
            sec = by_sector.get(x["sector"], [])
            if t in held:
                why = "already held"
            elif placed >= r.max_new_per_day:
                why = "daily entry limit (2)"
            elif n_pos + placed >= max_pos:
                why = f"max positions ({max_pos})"
            elif x["sector"] and len(sec) >= p.max_sector_positions:
                why = f"sector limit: {p.max_sector_positions} positions in {x['sector']}"
            elif x["sector"] and sum(sec) + est_value > p.max_sector_frac * eq:
                why = f"sector limit: over {p.max_sector_frac:.0%} of capital in {x['sector']}"
            elif est_size["shares"] == 0:
                why = "size rounds to 0"
            elif risk_used + est_size["risk"] > p.max_total_risk * eq + 1e-9:
                why = f"total open risk would exceed {p.max_total_risk:.0%}"
            if why:
                self.log(day, "pass", t, f"signal not taken: {why}")
                continue
            s.orders.append(Order(
                ticker=t, sector=x["sector"], signal_date=str(day), limit_price=x["limit_price"],
                pivot=x["pattern"]["pivot"], handle_low=x["handle_low"], atr14=x["atr14"],
                target_t1=x["target_t1"], adv20=x["adv20"], risk_frac=risk_frac, rs=x.get("rs"),
            ))
            placed += 1
            risk_used += est_size["risk"]
            by_sector.setdefault(x["sector"], []).append(est_value)
            self.log(day, "order", t, f"buy order for next open, limit {x['limit_price']:.2f}",
                     limit=x["limit_price"])
