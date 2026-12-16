"""Money flow and sector rotation for the weekly summary.

Price trends of index, style, sector and haven ETFs plus the watchlist, measured from weekly
closes, show where money has been moving. Input is one self-contained file:

flows.json {"as_of": "YYYY-MM-DD",
            "symbols": {"SPY": {"price": 688.57,
                                "bars": [{"start": "2026-09-14", "close": 761.69,
                                          "high": 763.57, "low": 749.60}, ...]}}}

`bars` are weekly bars, `start` is the first day of the bar's week, `price` is the latest price
(the weekly summary runs after the Friday close, so it is that close). Bars that start in the
week of `as_of` are ignored, so a partial current-week bar never counts.

Returns are measured from the close N completed weeks back: 1w (this week), 4w (about one
month), 13w (about one quarter). High and low span the last 13 completed weeks plus the price.

`build_from_robinhood` turns raw Robinhood MCP `get_equity_historicals` (interval "week") and
`get_equity_quotes` results into that file (`sd.py flows-import`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

DEFAULT_FLOWS: dict[str, Any] = {
    "indexes": ["SPY", "QQQ", "RSP", "IWM", "DIA"],
    "sectors": ["XLK", "SMH", "IGV", "XLC", "XLY", "XLP", "XLV", "XLF", "XLI", "XLE", "XLU", "XLB", "XLRE"],
    "havens": ["TLT", "HYG", "GLD", "USO"],
    "pairs": [["RSP", "SPY"], ["IWM", "SPY"], ["XLV", "XLK"], ["XLU", "XLK"],
              ["XLP", "XLY"], ["SMH", "SPY"], ["HYG", "TLT"]],
    "rebound_pct": 10.0,
}

LABELS = {
    "XLK": "Technology", "SMH": "Semiconductors", "IGV": "Software", "XLC": "Communication",
    "XLY": "Consumer discretionary", "XLP": "Consumer staples", "XLV": "Health care",
    "XLF": "Financials", "XLI": "Industrials", "XLE": "Energy", "XLU": "Utilities",
    "XLB": "Materials", "XLRE": "Real estate", "SPY": "S&P 500", "QQQ": "Nasdaq 100",
    "RSP": "S&P 500 equal weight", "IWM": "Russell 2000", "DIA": "Dow 30",
    "TLT": "Long Treasuries", "HYG": "High-yield bonds", "GLD": "Gold", "USO": "Oil",
}

WEEKS = (1, 4, 13)


@dataclass
class Trend:
    symbol: str
    price: float
    ret: dict[int, float | None]  # weeks back -> % return, None if not enough bars
    from_high: float | None
    from_low: float | None

    @property
    def r1(self) -> float | None:
        return self.ret[1]

    @property
    def r4(self) -> float | None:
        return self.ret[4]

    @property
    def r13(self) -> float | None:
        return self.ret[13]


def flows_settings(profile: dict[str, Any]) -> dict[str, Any]:
    out = dict(DEFAULT_FLOWS)
    out.update(profile.get("flows", {}))
    return out


def flow_symbols(settings: dict[str, Any]) -> list[str]:
    seen: list[str] = []
    for sym in settings["indexes"] + settings["sectors"] + settings["havens"] + [s for p in settings["pairs"] for s in p]:
        if sym not in seen:
            seen.append(sym)
    return seen


def load_flows(path: Path) -> tuple[date, dict[str, dict[str, Any]]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return date.fromisoformat(data["as_of"]), {k.upper(): v for k, v in data.get("symbols", {}).items()}


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def trend(symbol: str, entry: dict[str, Any], as_of: date) -> Trend:
    price = float(entry["price"])
    cutoff = _monday(as_of)
    bars = sorted((b for b in entry.get("bars", []) if date.fromisoformat(b["start"]) < cutoff),
                  key=lambda b: b["start"])
    ret: dict[int, float | None] = {}
    for n in WEEKS:
        ret[n] = (price / float(bars[-n]["close"]) - 1) * 100 if len(bars) >= n and float(bars[-n]["close"]) else None
    window = bars[-13:]
    if window:
        hi = max([float(b["high"]) for b in window] + [price])
        lo = min([float(b["low"]) for b in window] + [price])
        from_high, from_low = (price / hi - 1) * 100, (price / lo - 1) * 100
    else:
        from_high = from_low = None
    return Trend(symbol, price, ret, from_high, from_low)


def flow_direction(t: Trend, bench: Trend | None) -> str:
    """'in' when the symbol beat the benchmark over both 4 and 13 weeks, 'out' when it lagged
    over both, 'mixed' otherwise."""
    if bench is None or None in (t.r4, t.r13, bench.r4, bench.r13):
        return "n/a"
    ahead4, ahead13 = t.r4 > bench.r4, t.r13 > bench.r13
    return "in" if ahead4 and ahead13 else "out" if not ahead4 and not ahead13 else "mixed"


def stock_group(t: Trend, rebound_pct: float) -> str:
    """leading: up over 4 and 13 weeks. rebounding: down over 13 weeks but >= rebound_pct off
    the 13-week low. near lows: down over 4 weeks and < rebound_pct off the low. mixed: the rest."""
    if None in (t.r4, t.r13, t.from_low):
        return "n/a"
    if t.r4 >= 0 and t.r13 >= 0:
        return "leading"
    if t.r13 < 0 and t.from_low >= rebound_pct:
        return "rebounding"
    if t.r4 < 0 and t.from_low < rebound_pct:
        return "near lows"
    return "mixed"


# ------------------------------------------------------------ Robinhood input


def _ts(s: str | None) -> datetime | None:
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    if "." in s:  # trim nanoseconds to microseconds for fromisoformat
        head, tail = s.split(".", 1)
        frac, sep, tz = tail.partition("+") if "+" in tail else tail.partition("-")
        s = f"{head}.{frac[:6]}{sep}{tz}"
    return datetime.fromisoformat(s)


def _results(doc: dict[str, Any]) -> list[dict[str, Any]]:
    return doc.get("data", doc).get("results", [])


def build_from_robinhood(hist_docs: list[dict[str, Any]], quote_docs: list[dict[str, Any]], as_of: date) -> dict[str, Any]:
    """The price is the official close of `as_of` when the quote carries it (the weekly summary
    measures closes); otherwise the newer of the last regular / extended-hours trade."""
    prices: dict[str, float] = {}
    for doc in quote_docs:
        for r in _results(doc):
            close = r.get("close") or {}
            if close.get("price") and close.get("date") == as_of.isoformat():
                prices[r["symbol"].upper()] = float(close["price"])
                continue
            q = r.get("quote", r)
            reg, ext = q.get("last_trade_price"), q.get("last_non_reg_trade_price")
            t_reg, t_ext = _ts(q.get("venue_last_trade_time")), _ts(q.get("venue_last_non_reg_trade_time"))
            use_ext = ext and (not reg or (t_ext and t_reg and t_ext > t_reg))
            prices[r["symbol"].upper()] = float(ext if use_ext else reg)
    symbols: dict[str, Any] = {}
    for doc in hist_docs:
        for r in _results(doc):
            sym = r["symbol"].upper()
            if sym not in prices:
                continue
            bars = [{"start": b["begins_at"][:10], "close": float(b["close_price"]),
                     "high": float(b["high_price"]), "low": float(b["low_price"])}
                    for b in r.get("bars", []) if not b.get("interpolated")]
            symbols[sym] = {"price": prices[sym], "bars": bars}
    return {"as_of": as_of.isoformat(), "symbols": symbols}
