"""Simulate a proposed order plan against the ledger before suggesting it.

plan.json:
{"orders": [
  {"account": "main", "symbol": "TBIL", "side": "sell", "shares": 20, "price": 50.00},
  {"account": "main", "symbol": "AAA",  "side": "buy",  "shares": 5,  "price": 100}
]}
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .config import Config
from .ledger import Ledger, Position
from .market import Quote
from .portfolio import Breach, PortfolioView, build_portfolio, check_limits
from .washsale import open_windows, recent_buys


@dataclass
class Order:
    account: str
    symbol: str
    side: str
    shares: float
    price: float

    @property
    def amount(self) -> float:
        return self.shares * self.price


@dataclass
class PlanResult:
    before: PortfolioView
    after: PortfolioView
    breaches_before: list[Breach]
    breaches_after: list[Breach]
    warnings: list[str] = field(default_factory=list)


def load_plan(path: Path) -> list[Order]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [
        Order(o["account"], o["symbol"].upper(), o["side"].lower(), float(o["shares"]), float(o["price"]))
        for o in data["orders"]
    ]


def simulate(cfg: Config, ledger: Ledger, quotes: dict[str, Quote], orders: list[Order], today: date) -> PlanResult:
    before = build_portfolio(cfg, ledger, quotes)
    after_ledger = copy.deepcopy(ledger)
    warnings: list[str] = []
    window_days = cfg.rules["wash_sale"]["window_days"]
    known = {a.id for a in cfg.accounts}
    # Orders earlier in this same plan count too: a planned loss sale followed by a
    # planned re-buy (or the other way round) is a wash sale the ledger cannot show yet.
    planned_loss_sales: set[str] = set()
    planned_buys: set[str] = set()

    for o in orders:
        if o.account not in known:
            raise KeyError(f"unknown account in plan: {o.account}")
        pos = next((p for p in after_ledger.positions if p.account == o.account and p.symbol == o.symbol), None)
        cash_row = max((c for c in after_ledger.cash if c.account == o.account), key=lambda c: c.as_of, default=None)
        if cash_row is None:
            raise ValueError(f"no cash row for account {o.account}")

        if o.side == "buy":
            if cash_row.stock_cash < o.amount:
                warnings.append(f"{o.account}: buying {o.symbol} ${o.amount:,.2f} exceeds cash ${cash_row.stock_cash:,.2f} (would use margin)")
            for w in open_windows(ledger, today, window_days, o.symbol):
                warnings.append(f"WASH SALE: buying {o.symbol} before {w.ends} re-opens the {w.sale_date} loss of -${abs(w.loss):,.2f} ({w.account})")
            if o.symbol in planned_loss_sales:
                warnings.append(f"WASH SALE: this plan sells {o.symbol} at a loss and buys it back")
            planned_buys.add(o.symbol)
            cash_row.stock_cash -= o.amount
            if pos:
                pos.shares += o.shares
                pos.cost_basis += o.amount
            else:
                after_ledger.positions.append(Position(o.account, o.symbol, o.shares, o.amount, today, "planned"))
        elif o.side == "sell":
            if pos is None or pos.shares < o.shares:
                raise ValueError(f"{o.account}: cannot sell {o.shares} {o.symbol}, holding {pos.shares if pos else 0}")
            basis = pos.avg_cost * o.shares
            if o.amount < basis:
                buys = recent_buys(ledger, o.symbol, today, window_days)
                if buys:
                    warnings.append(f"WASH SALE: selling {o.symbol} at a loss with {len(buys)} buy(s) in the last {window_days} days")
                if o.symbol in planned_buys:
                    warnings.append(f"WASH SALE: this plan buys {o.symbol} and then sells it at a loss")
                planned_loss_sales.add(o.symbol)
                warnings.append(f"{o.symbol}: estimated loss -${basis - o.amount:,.2f}; no re-buy for {window_days} days in any account")
            pos.shares -= o.shares
            pos.cost_basis -= basis
            cash_row.stock_cash += o.amount
        else:
            raise ValueError(f"bad side: {o.side}")

    after = build_portfolio(cfg, after_ledger, quotes)
    return PlanResult(before, after, check_limits(cfg, before), check_limits(cfg, after), warnings)
