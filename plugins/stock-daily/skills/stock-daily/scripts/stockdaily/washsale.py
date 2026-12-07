"""Wash-sale windows: a loss sale opens a window of +/- N days (default 30)
across ALL accounts. Buying the same symbol inside it defers the loss."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .ledger import Ledger


@dataclass
class Window:
    symbol: str
    account: str
    sale_date: date
    loss: float
    ends: date  # last day on which a buy would still trigger the rule

    def days_left(self, today: date) -> int:
        return (self.ends - today).days


def open_windows(ledger: Ledger, today: date, window_days: int = 30, symbol: str | None = None) -> list[Window]:
    out = []
    for t in ledger.transactions:
        if t.side != "sell" or t.realized_pnl >= 0:
            continue
        if symbol and t.symbol != symbol.upper():
            continue
        ends = t.date + timedelta(days=window_days)
        if ends >= today:
            out.append(Window(t.symbol, t.account, t.date, round(t.realized_pnl, 2), ends))
    return sorted(out, key=lambda w: w.ends)


def recent_buys(ledger: Ledger, symbol: str, today: date, window_days: int = 30) -> list:
    """Buys of `symbol` in the last N days (any account): selling at a loss now
    would wash against them."""
    start = today - timedelta(days=window_days)
    return [t for t in ledger.transactions if t.side == "buy" and t.symbol == symbol.upper() and start <= t.date <= today]
