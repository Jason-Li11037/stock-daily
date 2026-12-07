"""Read the CSV ledger files. Schema: reference/ledger-schema.md."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path


def _d(value: str) -> date:
    return date.fromisoformat(value.strip())


def _f(value: str | None) -> float:
    value = (value or "").strip()
    return float(value) if value else 0.0


def _rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return [
            {k.strip(): (v or "").strip() for k, v in row.items() if k}
            for row in csv.DictReader(fh)
            if any((v or "").strip() for v in row.values())
        ]


@dataclass
class Position:
    account: str
    symbol: str
    shares: float
    cost_basis: float
    as_of: date
    note: str = ""

    @property
    def avg_cost(self) -> float:
        return self.cost_basis / self.shares if self.shares else 0.0


@dataclass
class Cash:
    account: str
    stock_cash: float
    as_of: date
    note: str = ""


@dataclass
class Anchor:
    date: date
    account: str
    cost: float
    note: str = ""


@dataclass
class Transaction:
    date: date
    account: str
    symbol: str
    side: str  # buy | sell
    shares: float
    price: float
    fees: float
    realized_pnl: float  # net of fees; only meaningful for sells
    note: str = ""

    @property
    def gross(self) -> float:
        return self.shares * self.price


@dataclass
class CashFlow:
    date: date
    account: str
    type: str  # deposit | withdrawal | transfer_in | transfer_out | dividend | interest | adjustment
    amount: float  # signed: + into the account, - out of it
    counterparty: str = ""
    note: str = ""


@dataclass
class ExternalRealized:
    broker: str
    realized_pnl: float
    note: str = ""


@dataclass
class Ledger:
    positions: list[Position]
    cash: list[Cash]
    anchors: list[Anchor]
    transactions: list[Transaction]
    cash_flows: list[CashFlow]
    external: list[ExternalRealized]

    def positions_for(self, account: str) -> list[Position]:
        return [p for p in self.positions if p.account == account and p.shares]

    def cash_for(self, account: str) -> float:
        rows = [c for c in self.cash if c.account == account]
        return max(rows, key=lambda c: c.as_of).stock_cash if rows else 0.0

    def latest_anchor(self, account: str) -> Anchor | None:
        rows = [a for a in self.anchors if a.account == account]
        return max(rows, key=lambda a: a.date) if rows else None


def load_ledger(ledger_dir: Path) -> Ledger:
    return Ledger(
        positions=[
            Position(r["account"], r["symbol"].upper(), _f(r["shares"]), _f(r["cost_basis"]), _d(r["as_of"]), r.get("note", ""))
            for r in _rows(ledger_dir / "positions.csv")
        ],
        cash=[
            Cash(r["account"], _f(r["stock_cash"]), _d(r["as_of"]), r.get("note", ""))
            for r in _rows(ledger_dir / "cash.csv")
        ],
        anchors=[
            Anchor(_d(r["date"]), r["account"], _f(r["cost"]), r.get("note", ""))
            for r in _rows(ledger_dir / "anchors.csv")
        ],
        transactions=[
            Transaction(
                _d(r["date"]), r["account"], r["symbol"].upper(), r["side"].lower(),
                _f(r["shares"]), _f(r["price"]), _f(r.get("fees")), _f(r.get("realized_pnl")), r.get("note", ""),
            )
            for r in _rows(ledger_dir / "transactions.csv")
        ],
        cash_flows=[
            CashFlow(_d(r["date"]), r["account"], r["type"].lower(), _f(r["amount"]), r.get("counterparty", ""), r.get("note", ""))
            for r in _rows(ledger_dir / "cash_flows.csv")
        ],
        external=[
            ExternalRealized(r["broker"], _f(r["realized_pnl"]), r.get("note", ""))
            for r in _rows(ledger_dir / "external_realized.csv")
        ],
    )
