"""Portfolio valuation, cash floor, concentration, realized profit, cost reconciliation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .config import Config
from .ledger import Ledger
from .market import Quote


@dataclass
class PositionView:
    account: str
    symbol: str
    shares: float
    cost_basis: float
    price: float | None
    prev_close: float | None

    @property
    def market_value(self) -> float:
        return self.shares * self.price if self.price is not None else self.cost_basis

    @property
    def unrealized(self) -> float:
        return self.market_value - self.cost_basis

    @property
    def unrealized_pct(self) -> float:
        return self.unrealized / self.cost_basis * 100 if self.cost_basis else 0.0

    @property
    def today_pnl(self) -> float:
        if self.price is None or self.prev_close is None:
            return 0.0
        return self.shares * (self.price - self.prev_close)


@dataclass
class AccountView:
    account: str
    positions: list[PositionView]
    stock_cash: float

    @property
    def stock_cost(self) -> float:
        return sum(p.cost_basis for p in self.positions)

    @property
    def stock_value(self) -> float:
        return sum(p.market_value for p in self.positions)

    @property
    def account_cost(self) -> float:
        return self.stock_cost + self.stock_cash

    @property
    def account_value(self) -> float:
        return self.stock_value + self.stock_cash


@dataclass
class PortfolioView:
    accounts: list[AccountView]
    cash_like_symbols: list[str] = field(default_factory=list)
    floor_counts_cash_like: bool = False

    @property
    def total_value(self) -> float:
        return sum(a.account_value for a in self.accounts)

    @property
    def total_cash(self) -> float:
        return sum(a.stock_cash for a in self.accounts)

    @property
    def cash_like_value(self) -> float:
        return sum(
            p.market_value for a in self.accounts for p in a.positions if p.symbol in self.cash_like_symbols
        )

    @property
    def floor_cash(self) -> float:
        """Cash measured against the floor: stock cash, plus cash-like ETFs when the rules say so."""
        return self.total_cash + (self.cash_like_value if self.floor_counts_cash_like else 0.0)

    def cash_ratio(self) -> float:
        return self.floor_cash / self.total_value if self.total_value else 0.0

    def symbol_value(self, symbol: str) -> float:
        return sum(p.market_value for a in self.accounts for p in a.positions if p.symbol == symbol)


def build_portfolio(cfg: Config, ledger: Ledger, quotes: dict[str, Quote]) -> PortfolioView:
    accounts = []
    for acct in cfg.accounts:
        views = []
        for p in ledger.positions_for(acct.id):
            q = quotes.get(p.symbol)
            views.append(
                PositionView(
                    p.account, p.symbol, p.shares, p.cost_basis,
                    q.price if q else None, q.prev_close if q else None,
                )
            )
        views.sort(key=lambda v: v.market_value, reverse=True)
        accounts.append(AccountView(acct.id, views, ledger.cash_for(acct.id)))
    cash_rules = cfg.rules["cash"]
    return PortfolioView(
        accounts,
        list(cash_rules.get("cash_like_symbols", [])),
        bool(cash_rules.get("floor_counts_cash_like", False)),
    )


# ------------------------------------------------------------ risk checks


@dataclass
class Breach:
    rule: str
    detail: str


def check_limits(cfg: Config, pf: PortfolioView) -> list[Breach]:
    rules = cfg.rules
    total = pf.total_value
    out: list[Breach] = []
    if total <= 0:
        return out
    floor = rules["cash"]["min_cash_ratio"]
    if pf.cash_ratio() < floor:
        need = floor * total - pf.floor_cash
        out.append(Breach("cash_floor", f"cash {pf.cash_ratio():.2%} < {floor:.0%}; need ${need:,.2f} more"))
    cash_like = set(pf.cash_like_symbols)
    symbols = {p.symbol for a in pf.accounts for p in a.positions} - cash_like
    max_single = rules["concentration"]["max_single"]
    for sym in sorted(symbols):
        share = pf.symbol_value(sym) / total
        if share > max_single:
            out.append(Breach("single", f"{sym} {share:.2%} > {max_single:.0%}"))
    for group in rules["concentration"].get("groups", []):
        val = sum(pf.symbol_value(s) for s in group["symbols"])
        if val / total > group["max"]:
            out.append(Breach(group["name"], f"{group['name']} {val / total:.2%} > {group['max']:.0%}"))
    return out


# ------------------------------------------------------- realized profit


@dataclass
class RealizedSummary:
    external: float
    trades: float
    dividends: float
    interest: float = 0.0  # 0 unless rules [profit].count_interest is on

    @property
    def broker_total(self) -> float:
        return self.trades + self.dividends + self.interest

    @property
    def total(self) -> float:
        return self.external + self.broker_total


def realized_summary(
    ledger: Ledger, since: date | None = None, until: date | None = None, count_interest: bool = False
) -> RealizedSummary:
    """Realized profit = closed trades (net of fees) + dividends (+ interest if count_interest).

    Interest (cash sweep, money market, broker cash interest) is always tracked in cash_flows;
    it counts as profit only when rules [profit].count_interest is true.
    External (pre-migration brokers) is only included when no date window is given.
    """

    def within(d: date) -> bool:
        return (since is None or d >= since) and (until is None or d <= until)

    trades = sum(t.realized_pnl for t in ledger.transactions if t.side == "sell" and within(t.date))
    dividends = sum(f.amount for f in ledger.cash_flows if f.type == "dividend" and within(f.date))
    interest = (
        sum(f.amount for f in ledger.cash_flows if f.type == "interest" and within(f.date)) if count_interest else 0.0
    )
    external = sum(e.realized_pnl for e in ledger.external) if since is None and until is None else 0.0
    return RealizedSummary(round(external, 2), round(trades, 2), round(dividends, 2), round(interest, 2))


# ------------------------------------------------ account cost reconcile


@dataclass
class CostCheck:
    account: str
    anchor_date: date | None
    anchor_cost: float
    realized_since: float
    flows_since: float
    expected: float
    actual: float

    @property
    def diff(self) -> float:
        return round(self.actual - self.expected, 2)


def reconcile_cost(cfg: Config, ledger: Ledger) -> list[CostCheck]:
    """expected = latest anchor + realized after it + cash flows after it (all signed).

    actual = sum(position cost_basis) + stock_cash.
    Events dated on the anchor date are considered already inside the anchor.
    """
    out = []
    for acct in cfg.accounts:
        anchor = ledger.latest_anchor(acct.id)
        start = anchor.date if anchor else date.min
        realized = sum(
            t.realized_pnl for t in ledger.transactions if t.account == acct.id and t.side == "sell" and t.date > start
        )
        flows = sum(f.amount for f in ledger.cash_flows if f.account == acct.id and f.date > start)
        expected = (anchor.cost if anchor else 0.0) + realized + flows
        actual = sum(p.cost_basis for p in ledger.positions_for(acct.id)) + ledger.cash_for(acct.id)
        out.append(
            CostCheck(acct.id, anchor.date if anchor else None, anchor.cost if anchor else 0.0,
                      round(realized, 2), round(flows, 2), round(expected, 2), round(actual, 2))
        )
    return out
