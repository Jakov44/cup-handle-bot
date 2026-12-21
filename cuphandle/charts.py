"""Chart of one detection, for the F0 visual review."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from .detector import Bars, Pattern  # noqa: E402
from .indicators import sma  # noqa: E402


def plot_pattern(bars: Bars, pat: Pattern, out: Path, title: str = "",
                 breakout: int | None = None, after: int = 60) -> Path:
    start = max(0, pat.left_rim - 60)
    end = min(len(bars), (breakout if breakout is not None else pat.handle_end) + after + 1)
    x = np.arange(start, end)
    h, lo, c, v = (a[start:end] for a in (bars.high, bars.low, bars.close, bars.volume))
    ma50 = sma(bars.close, 50)[start:end]
    ma200 = sma(bars.close, 200)[start:end]

    fig, (ax, axv) = plt.subplots(2, 1, figsize=(11, 6), sharex=True,
                                  gridspec_kw={"height_ratios": [3, 1]})
    ax.vlines(x, lo, h, color="#888", linewidth=0.8)
    ax.plot(x, c, color="#222", linewidth=1.0, label="close")
    ax.plot(x, ma50, color="#3a7bd5", linewidth=0.8, label="50 DMA")
    ax.plot(x, ma200, color="#d58a3a", linewidth=0.8, label="200 DMA")

    ax.axvspan(pat.left_rim, pat.right_rim, color="#4caf50", alpha=0.08, label="cup")
    ax.axvspan(pat.right_rim, pat.handle_end, color="#ff9800", alpha=0.15, label="handle")
    ax.hlines(pat.pivot, pat.left_rim, end - 1, colors="#c62828", linestyles="--",
              linewidth=1, label=f"pivot {pat.pivot:.2f}")
    ax.hlines(pat.bottom_price + 0.2 * (pat.left_rim_price - pat.bottom_price),
              pat.left_rim, pat.right_rim, colors="#4caf50", linestyles=":", linewidth=0.8)
    ax.scatter([pat.left_rim, pat.bottom, pat.right_rim],
               [pat.left_rim_price, pat.bottom_price, pat.pivot],
               color=["#2e7d32", "#1565c0", "#2e7d32"], zorder=5, s=30)
    if breakout is not None:
        ax.scatter([breakout], [bars.close[breakout]], marker="^", color="#c62828", s=80, zorder=6,
                   label="breakout")
        ax.axvline(breakout, color="#c62828", alpha=0.25)
        if breakout + 1 < end:
            ax.axvspan(breakout + 0.5, end - 1, color="#000", alpha=0.03)  # what came after

    colors = np.where(np.isin(x, np.arange(pat.right_rim, pat.handle_end + 1)), "#ff9800", "#9e9e9e")
    if breakout is not None and start <= breakout < end:
        colors[breakout - start] = "#c62828"
    axv.bar(x, v, color=colors, width=1.0)
    axv.plot(x, sma(bars.volume, 50)[start:end], color="#333", linewidth=0.8)

    ticks = np.linspace(start, end - 1, 8).astype(int)
    axv.set_xticks(ticks)
    axv.set_xticklabels([str(np.datetime_as_string(bars.dates[i], unit="D")) for i in ticks],
                        fontsize=8)
    ax.set_title(title, fontsize=10, loc="left")
    ax.legend(fontsize=7, loc="upper left", ncol=4)
    ax.grid(alpha=0.2)
    axv.grid(alpha=0.2)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=90)
    plt.close(fig)
    return out
