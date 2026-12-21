"""Universe of ~1500 US stocks (spec section 3).

v1 source: the current S&P 500 + S&P 400 + S&P 600 constituent lists from
Wikipedia, which also give the GICS sector (needed for the sector limit in
section 8). This is a *current* list, so a historical scan on it has
survivorship bias; the F1 backtest needs a point-in-time vendor (spec 10).
"""
from __future__ import annotations

from io import StringIO
from pathlib import Path

import pandas as pd
import requests

PAGES = {
    "sp500": "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
    "sp400": "https://en.wikipedia.org/wiki/List_of_S%26P_400_companies",
    "sp600": "https://en.wikipedia.org/wiki/List_of_S%26P_600_companies",
}
HEADERS = {"User-Agent": "cup-handle-bot/0.1 (research script)"}
UNIVERSE_FILE = Path("data/universe.csv")


def _fetch_index(name: str, url: str) -> pd.DataFrame:
    html = requests.get(url, headers=HEADERS, timeout=30).text
    for t in pd.read_html(StringIO(html)):
        cols = {str(c).lower(): c for c in t.columns}
        sym = next((cols[c] for c in cols if c in ("symbol", "ticker symbol", "ticker")), None)
        sec = next((cols[c] for c in cols if "sector" in c), None)
        if sym is not None and sec is not None and len(t) > 100:
            out = pd.DataFrame({"ticker": t[sym].astype(str).str.strip(), "sector": t[sec], "index": name})
            # Yahoo uses '-' for share classes (BRK.B -> BRK-B)
            out["ticker"] = out["ticker"].str.replace(".", "-", regex=False)
            return out
    raise RuntimeError(f"No constituent table found on {url}")


def refresh_universe(path: Path = UNIVERSE_FILE) -> pd.DataFrame:
    df = pd.concat([_fetch_index(n, u) for n, u in PAGES.items()], ignore_index=True)
    df = df.drop_duplicates("ticker").sort_values("ticker").reset_index(drop=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    return df


def load_universe(path: Path = UNIVERSE_FILE, refresh: bool = False) -> pd.DataFrame:
    if refresh or not path.exists():
        return refresh_universe(path)
    return pd.read_csv(path)
