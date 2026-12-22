"""Performance report (spec section 10 metrics) from a simulation state."""
from __future__ import annotations

import math

import pandas as pd


def _drawdown(eq: pd.Series) -> tuple[float, int, pd.Series]:
    peak = eq.cummax()
    dd = eq / peak - 1
    # longest stretch below a previous peak, in trading days
    longest = cur = 0
    for under in (dd < 0):
        cur = cur + 1 if under else 0
        longest = max(longest, cur)
    return float(dd.min()), longest, dd


def report(state: dict, benchmark: pd.Series | None = None) -> dict:
    """`state` is State.to_dict(); `benchmark` an optional close series (SPY)."""
    curve = pd.DataFrame(state["equity_curve"])
    trades = pd.DataFrame(state["trades"])
    out: dict = {"start_capital": state["start_capital"], "trades": len(trades),
                 "halts": [e for e in state.get("events", []) if e["kind"] == "halt"]}
    if curve.empty:
        return out
    curve["date"] = pd.to_datetime(curve["date"])
    eq = curve.set_index("date")["equity"].astype(float)
    start_eq = float(state["start_capital"])
    years = max((eq.index[-1] - eq.index[0]).days / 365.25, 1 / 365.25)
    total = eq.iloc[-1] / start_eq - 1
    daily = eq.pct_change().dropna()
    max_dd, dd_days, dd = _drawdown(pd.concat([pd.Series([start_eq], index=[eq.index[0] - pd.Timedelta(days=1)]), eq]))
    downside = daily[daily < 0].std()
    out.update({
        "first_day": str(eq.index[0].date()), "last_day": str(eq.index[-1].date()),
        "equity": float(eq.iloc[-1]), "total_return": float(total),
        "cagr": float((1 + total) ** (1 / years) - 1) if years >= 1 else None,
        "max_drawdown": max_dd, "max_drawdown_days": dd_days,
        "avg_drawdown": float(dd[dd < 0].mean()) if (dd < 0).any() else 0.0,
        "current_drawdown": float(dd.iloc[-1]),
        "sharpe": float(daily.mean() / daily.std() * math.sqrt(252)) if daily.std() > 0 else None,
        "sortino": float(daily.mean() / downside * math.sqrt(252)) if downside and downside > 0 else None,
        "avg_exposure": float((curve["exposure"] / curve["equity"]).mean()),
    })
    if benchmark is not None:
        b = benchmark[(benchmark.index >= eq.index[0]) & (benchmark.index <= eq.index[-1])]
        if len(b) > 1:
            out["benchmark_return"] = float(b.iloc[-1] / b.iloc[0] - 1)
    if trades.empty:
        return out
    wins, losses = trades[trades["pnl"] > 0], trades[trades["pnl"] <= 0]
    gross_win, gross_loss = wins["pnl"].sum(), -losses["pnl"].sum()
    trades["year"] = pd.to_datetime(trades["exit_date"]).dt.year
    by_year = eq.groupby(eq.index.year).last()
    prev = by_year.shift(1).fillna(start_eq)
    year_ret = (by_year / prev - 1)
    out.update({
        "win_rate": float(len(wins) / len(trades)),
        "avg_win": float(wins["return"].mean()) if len(wins) else None,
        "avg_loss": float(losses["return"].mean()) if len(losses) else None,
        "expectancy_r": float(trades["r_multiple"].mean()),
        "profit_factor": float(gross_win / gross_loss) if gross_loss > 0 else None,
        "worst_trade_r": float(trades["r_multiple"].min()),
        "best_trade_r": float(trades["r_multiple"].max()),
        "avg_bars_held": float(trades["bars_held"].mean()),
        "exit_reasons": trades["exit_reason"].value_counts().to_dict(),
        "years": {str(y): {"return": float(r),
                           "trades": int((trades["year"] == y).sum())} for y, r in year_ret.items()},
        "positive_years": float((year_ret > 0).mean()),
    })
    return out


def format_report(r: dict) -> str:
    pct = lambda x: "-" if x is None else f"{x:+.1%}"   # noqa: E731
    num = lambda x, f="{:.2f}": "-" if x is None else f.format(x)  # noqa: E731
    lines = [
        f"Period {r.get('first_day')} to {r.get('last_day')}: equity {r.get('equity', 0):,.0f} "
        f"(start {r['start_capital']:,.0f})",
        f"Return {pct(r.get('total_return'))}, CAGR {pct(r.get('cagr'))}, "
        f"SPY {pct(r.get('benchmark_return'))}",
        f"Max drawdown {pct(r.get('max_drawdown'))} ({r.get('max_drawdown_days', 0)} days), "
        f"Sharpe {num(r.get('sharpe'))}, Sortino {num(r.get('sortino'))}, "
        f"avg exposure {num(r.get('avg_exposure'), '{:.0%}')}",
        f"Trades {r['trades']}, win rate {num(r.get('win_rate'), '{:.0%}')}, "
        f"expectancy {num(r.get('expectancy_r'))}R, profit factor {num(r.get('profit_factor'))}, "
        f"worst {num(r.get('worst_trade_r'))}R, best {num(r.get('best_trade_r'))}R",
    ]
    if r.get("halts"):
        lines.append(f"Halts (drawdown / losing streak): {len(r['halts'])}, first {r['halts'][0]['date']}")
    if r.get("exit_reasons"):
        lines.append("Exits: " + ", ".join(f"{k} {v}" for k, v in r["exit_reasons"].items()))
    if r.get("years"):
        lines.append("Years: " + ", ".join(f"{y} {v['return']:+.1%} ({v['trades']})"
                                          for y, v in r["years"].items()))
    return "\n".join(lines)
