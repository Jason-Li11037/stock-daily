"""Market data inputs (quotes + slow data) and the per-symbol calculations.

quotes.json   {"as_of": "...", "quotes": {"NVDA": {"price": 130.8, "prev_close": 138.81}}}
slow-data.json {"as_of": "YYYY-MM-DD", "symbols": {"NVDA": {"sma50": .., "sma200": ..,
                "target_mean": .., "ratings": {"buy": 54, "hold": 14, "sell": 2},
                "pe": 14.9, "pe_type": "TTM" | "Forward", "next_earnings": "YYYY-MM-DD" | null}},
                "macro": {...}}   # optional; free-form notes for the skill's macro dashboard,
                                  # not read by the CLI

`prev_close` must be the split-adjusted previous close (Robinhood: adjusted_previous_close).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from .weeks import week_bounds


@dataclass
class Quote:
    symbol: str
    price: float
    prev_close: float

    @property
    def day_pct(self) -> float:
        return (self.price / self.prev_close - 1) * 100 if self.prev_close else 0.0


@dataclass
class Slow:
    symbol: str
    sma50: float | None = None
    sma200: float | None = None
    target_mean: float | None = None
    buy: int | None = None
    hold: int | None = None
    sell: int | None = None
    pe: float | None = None
    pe_type: str = "TTM"
    next_earnings: str | None = None


def load_quotes(path: Path) -> tuple[str, dict[str, Quote]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    quotes = {
        sym.upper(): Quote(sym.upper(), float(q["price"]), float(q["prev_close"]))
        for sym, q in data.get("quotes", {}).items()
    }
    return str(data.get("as_of", "")), quotes


def load_slow(path: Path) -> tuple[str, dict[str, Slow]]:
    path = Path(path)
    if not path.exists():
        return "", {}
    data = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, Slow] = {}
    for sym, s in data.get("symbols", {}).items():
        ratings = s.get("ratings") or {}
        out[sym.upper()] = Slow(
            symbol=sym.upper(),
            sma50=s.get("sma50"),
            sma200=s.get("sma200"),
            target_mean=s.get("target_mean"),
            buy=ratings.get("buy"),
            hold=ratings.get("hold"),
            sell=ratings.get("sell"),
            pe=s.get("pe"),
            pe_type=s.get("pe_type", "TTM"),
            next_earnings=s.get("next_earnings"),
        )
    return str(data.get("as_of", "")), out


def slow_cache_is_stale(as_of: str, today: date, missing: list[str], week_start: str = "monday") -> bool:
    """Stale if older than the first day of this week (Monday, or Sunday), absent, or missing symbols."""
    if not as_of or missing:
        return True
    start, _ = week_bounds(today, week_start)
    return date.fromisoformat(as_of) < start


# ---------------------------------------------------------------- buy range


@dataclass
class BuyRange:
    symbol: str
    price: float
    lower: float | None
    upper: float | None
    downtrend: bool
    status: str  # in_range | below_support | above_range | no_range | no_data

    def label(self) -> str:
        return {
            "in_range": "IN RANGE",
            "below_support": "below support - watch",
            "above_range": f"high - wait for pullback to ${self.upper:,.2f}" if self.upper else "high",
            "no_range": "no valid range - wait",
            "no_data": "no SMA data",
        }[self.status]


def buy_range(quote: Quote, slow: Slow | None, rules: dict[str, Any]) -> BuyRange:
    """Ideal buy range.

    upper = min(SMA50 * 1.03, target_mean * 0.85)   (ETF / no target: SMA50 * 1.03)
    lower = SMA200 * 0.97
    downtrend (SMA50 < SMA200 * 0.98): lower = SMA50 * 0.93, tranche small.
    """
    r = rules["buy_range"]
    if slow is None or slow.sma50 is None or slow.sma200 is None:
        return BuyRange(quote.symbol, quote.price, None, None, False, "no_data")
    upper = slow.sma50 * r["upper_sma50_mult"]
    if slow.target_mean:
        upper = min(upper, slow.target_mean * r["upper_target_mult"])
    downtrend = slow.sma50 < slow.sma200 * r["downtrend_sma50_vs_sma200"]
    lower = slow.sma50 * r["downtrend_lower_sma50_mult"] if downtrend else slow.sma200 * r["lower_sma200_mult"]
    if upper <= lower:
        status = "no_range"
    elif quote.price < lower:
        status = "below_support"
    elif quote.price <= upper:
        status = "in_range"
    else:
        status = "above_range"
    return BuyRange(quote.symbol, quote.price, lower, upper, downtrend, status)


def upside_pct(quote: Quote, slow: Slow | None) -> float | None:
    if slow is None or not slow.target_mean:
        return None
    return (slow.target_mean / quote.price - 1) * 100


def movers(quotes: dict[str, Quote], threshold_pct: float) -> list[Quote]:
    hits = [q for q in quotes.values() if abs(q.day_pct) >= threshold_pct]
    return sorted(hits, key=lambda q: q.day_pct)
