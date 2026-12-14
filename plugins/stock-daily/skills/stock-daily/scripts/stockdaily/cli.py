"""Command line entry point. Every command prints Markdown so the model can
paste results straight into its answer.

    python3 sd.py table      --quotes q.json            # module 1 summary table
    python3 sd.py ranges     --quotes q.json            # ideal buy ranges
    python3 sd.py portfolio  --quotes q.json            # module 5 holdings view
    python3 sd.py reconcile                              # module 4 account cost check
    python3 sd.py realized   [--since D --until D]      # realized profit
    python3 sd.py washsale   [--symbol X]               # open wash-sale windows
    python3 sd.py plan       --quotes q.json --plan p.json
    python3 sd.py validate                               # ledger sanity checks
    python3 sd.py symbols                                # symbols to quote today
    python3 sd.py week       [--date D]                 # week branch, report path, slow-cache status, old branches
    python3 sd.py trades     [--date D | --since D --until D]  # trade + cash-flow table (default: this week)

Ledger root: --ledger > $STOCK_LEDGER_DIR > current directory.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import date
from pathlib import Path

from .config import Config, load_config
from .ledger import Ledger, load_ledger
from .market import buy_range, load_quotes, load_slow, movers, slow_cache_is_stale, upside_pct
from .plan import load_plan, simulate
from .portfolio import PortfolioView, build_portfolio, check_limits, realized_summary, reconcile_cost
from .washsale import open_windows
from .weeks import old_branches, prune_cutoff, week_bounds, week_branch, weekly_report_path


def _money(x: float) -> str:
    return f"-${abs(x):,.2f}" if x < 0 else f"${x:,.2f}"


def _signed(x: float) -> str:
    return f"+{_money(x)}" if x > 0 else _money(x)


def _table(headers: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(lines)


def _ordered_symbols(cfg: Config, ledger: Ledger, quotes: dict) -> list[str]:
    held = [p.symbol for p in ledger.positions if p.shares]
    bench = cfg.profile.get("benchmark", "")
    order: list[str] = []
    for s in held + cfg.symbols() + sorted(quotes):
        if s and s not in order and s != bench:
            order.append(s)
    if bench:
        order.append(bench)
    return [s for s in order if s in quotes]


def _table_symbols(cfg: Config, ledger: Ledger, quotes: dict) -> list[str]:
    """Price-table order: holdings first, then the watchlist by day % (highest first),
    benchmark last. Ties keep the watchlist order."""
    order = _ordered_symbols(cfg, ledger, quotes)
    held = {p.symbol for p in ledger.positions if p.shares}
    bench = cfg.profile.get("benchmark", "")
    top = [s for s in order if s in held and s != bench]
    rest = [s for s in order if s not in held and s != bench]
    rest.sort(key=lambda s: -quotes[s].day_pct)
    return top + rest + ([bench] if bench in order else [])


# ----------------------------------------------------------------- commands


def _git_cfg(cfg: Config) -> dict:
    return cfg.profile.get("git", {})


def _week_start(cfg: Config) -> str:
    """[git] week_start: "monday" (default) or "sunday"."""
    return str(_git_cfg(cfg).get("week_start", "monday")).lower()


def _git(root: Path, *args: str) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None


def _old_branch_lines(cfg: Config, today: date, week_start: str, keep: int) -> list[str]:
    """Week branches past the kept window, each with whether it is fully merged into main."""
    refs = _git(cfg.root, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes/origin")
    if refs is None or refs.returncode != 0:
        return ["Old branches: n/a (not a git repository)"]
    local, remote = set(), set()
    for ref in refs.stdout.split():
        if ref.startswith("refs/heads/"):
            local.add(ref.removeprefix("refs/heads/"))
        elif ref.startswith("refs/remotes/origin/"):
            remote.add(ref.removeprefix("refs/remotes/origin/"))
    main_ref = "refs/remotes/origin/main" if "main" in remote else "refs/heads/main" if "main" in local else None
    cutoff = prune_cutoff(today, week_start, keep)
    old = old_branches(sorted(local | remote), today, week_start, keep)
    head = f"Old branches (keep this week + {keep} earlier; started before {cutoff.isoformat()}):"
    if not old:
        return [f"{head} none"]
    lines = [head]
    for name in old:
        where = [w for w, s in (("local", local), ("origin", remote)) if name in s]
        refs_ = [f"refs/heads/{name}"] * (name in local) + [f"refs/remotes/origin/{name}"] * (name in remote)
        merged = main_ref is not None and all(
            (r := _git(cfg.root, "merge-base", "--is-ancestor", ref, main_ref)) is not None and r.returncode == 0
            for ref in refs_)
        verdict = "merged into main - delete" if merged else "NOT merged into main - keep, tell the user"
        lines.append(f"- {name} ({' + '.join(where)}): {verdict}")
    return lines


def _quote_symbols(cfg: Config, ledger: Ledger) -> list[str]:
    """Holdings + core symbols + watchlist + benchmark, de-duplicated."""
    held = [p.symbol for p in ledger.positions if p.shares]
    syms: list[str] = []
    for s in held + cfg.symbols():
        if s not in syms:
            syms.append(s)
    return syms


def cmd_symbols(cfg: Config, ledger: Ledger, args) -> str:
    syms = _quote_symbols(cfg, ledger)
    batches = [syms[i : i + 20] for i in range(0, len(syms), 20)]
    return "\n".join(",".join(b) for b in batches)


def cmd_table(cfg: Config, ledger: Ledger, args) -> str:
    as_of, quotes = load_quotes(args.quotes)
    slow_as_of, slow = load_slow(args.slow or cfg.cache_dir / "slow-data.json")
    held = {p.symbol for p in ledger.positions if p.shares}
    rows = []
    for sym in _table_symbols(cfg, ledger, quotes):
        q, s = quotes[sym], slow.get(sym)
        up = upside_pct(q, s)
        pe = f"{s.pe:.1f} ({s.pe_type})" if s and s.pe is not None else "-"
        rating = f"{s.buy}/{s.hold}/{s.sell}" if s and s.buy is not None else "-"
        tgt = f"{s.target_mean:,.2f}" if s and s.target_mean else "-"
        name = f"**{sym}** (held)" if sym in held else sym
        rows.append([name, f"{q.price:,.2f}", f"{q.day_pct:+.2f}%", pe, tgt, f"{up:+.1f}%" if up is not None else "-", rating])
    thr = cfg.rules["movers"]["threshold_pct"]
    mv = movers(quotes, thr)
    out = [f"Prices as of {as_of}; slow data as of {slow_as_of or 'n/a'}", "",
           _table(["Symbol", "Price", "Day %", "PE", "Target", "Upside", "Buy/Hold/Sell"], rows), ""]
    out.append(f"Movers >= +/-{thr:g}%: " + (", ".join(f"{q.symbol} {q.day_pct:+.1f}%" for q in mv) or "none"))
    missing = [s for s in _quote_symbols(cfg, ledger) if s not in slow]
    if slow_cache_is_stale(slow_as_of, date.today(), missing, _week_start(cfg)):
        out.append(f"\nSLOW CACHE STALE - refresh (missing: {', '.join(missing) or 'none'})")
    return "\n".join(out)


def cmd_ranges(cfg: Config, ledger: Ledger, args) -> str:
    _, quotes = load_quotes(args.quotes)
    _, slow = load_slow(args.slow or cfg.cache_dir / "slow-data.json")
    rows = []
    for sym in _ordered_symbols(cfg, ledger, quotes):
        q, s = quotes[sym], slow.get(sym)
        br = buy_range(q, s, cfg.rules)
        vs = lambda m: f"{(q.price / m - 1) * 100:+.1f}%" if m else "-"  # noqa: E731
        rows.append([
            sym, f"{q.price:,.2f}",
            f"{s.sma50:,.2f} ({vs(s.sma50)})" if s and s.sma50 else "-",
            f"{s.sma200:,.2f} ({vs(s.sma200)})" if s and s.sma200 else "-",
            f"{br.lower:,.2f}-{br.upper:,.2f}" if br.lower and br.upper else "-",
            ("downtrend, small tranches only; " if br.downtrend else "") + br.label(),
        ])
    return _table(["Symbol", "Price", "SMA50 (vs)", "SMA200 (vs)", "Range", "Status"], rows)


def _portfolio_md(cfg: Config, pf: PortfolioView) -> str:
    out = []
    for av in pf.accounts:
        acct = cfg.account(av.account)
        title = f"{acct.label or acct.id}" + (f" ••••{acct.last4}" if acct.last4 else "")
        rows = []
        for p in av.positions:
            rows.append([
                p.symbol, f"{p.shares:g}", f"{p.cost_basis / p.shares:,.4f}" if p.shares else "-",
                _money(p.cost_basis), f"{p.price:,.2f}" if p.price is not None else "n/a",
                _money(p.market_value), _signed(p.unrealized), f"{p.unrealized_pct:+.2f}%",
                _signed(p.today_pnl), f"{p.market_value / av.account_value:.1%}" if av.account_value else "-",
            ])
        out.append(f"### {title}")
        out.append(_table(["Symbol", "Shares", "Avg", "Cost", "Price", "Value", "Unrealized", "Unreal %", "Today", "Weight"], rows) if rows else "(no positions)")
        out.append(
            f"Stock cost {_money(av.stock_cost)} | stock value {_money(av.stock_value)} | "
            f"unrealized {_signed(av.stock_value - av.stock_cost)} | cash {_money(av.stock_cash)} | "
            f"account cost {_money(av.account_cost)} (whole dollars: {'yes' if round(av.account_cost, 2) == round(av.account_cost) else 'no'}) | "
            f"account value {_money(av.account_value)}\n"
        )
    total_cost = sum(a.account_cost for a in pf.accounts)
    today = sum(p.today_pnl for a in pf.accounts for p in a.positions)
    unreal = sum(a.stock_value - a.stock_cost for a in pf.accounts)
    floor = cfg.rules["cash"]["min_cash_ratio"]
    out.append(
        f"**All accounts:** cost {_money(total_cost)} | value {_money(pf.total_value)} | unrealized {_signed(unreal)} | "
        f"today {_signed(today)} | cash {_money(pf.total_cash)} = {pf.cash_ratio():.2%} of value (floor {floor:.0%}) | "
        f"cash-like ETFs {_money(pf.cash_like_value)}"
    )
    return "\n".join(out)


def cmd_portfolio(cfg: Config, ledger: Ledger, args) -> str:
    as_of, quotes = load_quotes(args.quotes)
    pf = build_portfolio(cfg, ledger, quotes)
    breaches = check_limits(cfg, pf)
    tail = "\n\nLimit breaches:\n" + "\n".join(f"- {b.detail}" for b in breaches) if breaches else "\n\nAll limits OK."
    return f"Prices as of {as_of}\n\n" + _portfolio_md(cfg, pf) + tail


def cmd_reconcile(cfg: Config, ledger: Ledger, args) -> str:
    rows = []
    for c in reconcile_cost(cfg, ledger):
        rows.append([c.account, str(c.anchor_date or "-"), _money(c.anchor_cost), _signed(c.realized_since),
                     _signed(c.flows_since), _money(c.expected), _money(c.actual),
                     "OK" if abs(c.diff) < 0.01 else _signed(c.diff)])
    return _table(["Account", "Anchor date", "Anchor", "+Realized", "+Flows", "Expected", "Actual (ledger)", "Diff"], rows)


def cmd_realized(cfg: Config, ledger: Ledger, args) -> str:
    since = date.fromisoformat(args.since) if args.since else None
    until = date.fromisoformat(args.until) if args.until else None
    count_interest = bool(cfg.rules.get("profit", {}).get("count_interest", False))
    r = realized_summary(ledger, since, until, count_interest)
    lines = [f"Trades (net of fees): {_signed(r.trades)}", f"Dividends: {_signed(r.dividends)}"]
    if count_interest:
        lines.append(f"Interest (cash / money market): {_signed(r.interest)}")
    lines.append(f"Broker subtotal: {_signed(r.broker_total)}")
    if since is None and until is None:
        lines += [f"External brokers (history): {_signed(r.external)}", f"**Total realized: {_signed(r.total)}**"]
    return "\n".join(lines)


def cmd_washsale(cfg: Config, ledger: Ledger, args) -> str:
    today = date.fromisoformat(args.date) if args.date else date.today()
    ws = open_windows(ledger, today, cfg.rules["wash_sale"]["window_days"], args.symbol)
    if not ws:
        return "No open wash-sale windows."
    rows = [[w.symbol, w.account, str(w.sale_date), _money(w.loss), str(w.ends), str(w.days_left(today))] for w in ws]
    return _table(["Symbol", "Account", "Loss sale", "Loss", "Window ends", "Days left"], rows)


def cmd_plan(cfg: Config, ledger: Ledger, args) -> str:
    _, quotes = load_quotes(args.quotes)
    today = date.fromisoformat(args.date) if args.date else date.today()
    res = simulate(cfg, ledger, quotes, load_plan(args.plan), today)
    rows = []
    for b, a in zip(res.before.accounts, res.after.accounts):
        rows.append([b.account, _money(b.stock_cash), _money(a.stock_cash)])
    floor = cfg.rules["cash"]["min_cash_ratio"]
    out = [
        _table(["Account", "Cash before", "Cash after"], rows),
        "",
        f"Cash ratio: {res.before.cash_ratio():.2%} -> {res.after.cash_ratio():.2%} (floor {floor:.0%})",
        "",
        "Breaches after plan:" if res.breaches_after else "No limit breaches after plan.",
    ]
    out += [f"- {b.detail}" for b in res.breaches_after]
    if res.warnings:
        out += ["", "Warnings:"] + [f"- {w}" for w in res.warnings]
    return "\n".join(out)


def cmd_validate(cfg: Config, ledger: Ledger, args) -> str:
    problems = []
    ids = {a.id for a in cfg.accounts}
    if not ids:
        problems.append("config/accounts.toml defines no accounts")
    for coll, name in [(ledger.positions, "positions"), (ledger.cash, "cash"), (ledger.anchors, "anchors"),
                       (ledger.transactions, "transactions"), (ledger.cash_flows, "cash_flows")]:
        for row in coll:
            if row.account not in ids:
                problems.append(f"{name}: unknown account {row.account!r}")
    for t in ledger.transactions:
        if t.side not in ("buy", "sell"):
            problems.append(f"transactions: bad side {t.side!r} on {t.date} {t.symbol}")
        if t.side == "buy" and t.realized_pnl:
            problems.append(f"transactions: buy with realized_pnl on {t.date} {t.symbol}")
    valid_types = {"deposit", "withdrawal", "transfer_in", "transfer_out", "dividend", "interest", "adjustment"}
    for f in ledger.cash_flows:
        if f.type not in valid_types:
            problems.append(f"cash_flows: bad type {f.type!r} on {f.date}")
        if f.type in ("withdrawal", "transfer_out") and f.amount > 0:
            problems.append(f"cash_flows: {f.type} on {f.date} should be negative")
        if f.type in ("deposit", "transfer_in") and f.amount < 0:
            problems.append(f"cash_flows: {f.type} on {f.date} should be positive")
    seen = set()
    for p in ledger.positions:
        if p.shares < 0 or p.cost_basis < 0:
            problems.append(f"positions: negative shares or cost for {p.account} {p.symbol}")
        key = (p.account, p.symbol)
        if key in seen:
            problems.append(f"positions: duplicate row {key}")
        seen.add(key)
    return "Ledger OK." if not problems else "Problems:\n" + "\n".join(f"- {p}" for p in problems)


def cmd_week(cfg: Config, ledger: Ledger, args) -> str:
    today = date.fromisoformat(args.date) if args.date else date.today()
    ws = _week_start(cfg)
    start, end = week_bounds(today, ws)
    report = cfg.root / "reports" / "daily" / f"{today.isoformat()}.md"
    slow_as_of, slow = load_slow(args.slow or cfg.cache_dir / "slow-data.json")
    missing = [s for s in _quote_symbols(cfg, ledger) if s not in slow]
    stale = slow_cache_is_stale(slow_as_of, today, missing, ws)
    weekly = bool(_git_cfg(cfg).get("weekly_branch", False))
    lines = [
        f"Week: {start.isoformat()} ({start:%a}) to {end.isoformat()} ({end:%a})",
        f"Branch: {week_branch(today, ws)}" + ("" if weekly else " (weekly_branch is off: commit to the current branch)"),
        f"Daily report: reports/daily/{today.isoformat()}.md ({'exists - update it' if report.exists() else 'new'})",
        f"Weekly report: {weekly_report_path(today, ws)}",
        f"Slow cache: {'STALE - refresh' if stale else 'fresh'} (as_of {slow_as_of or 'n/a'}"
        + (f"; missing {', '.join(missing)}" if missing else "") + ")",
    ]
    keep = int(_git_cfg(cfg).get("keep_weeks", 0))
    if weekly and keep > 0:
        lines += _old_branch_lines(cfg, today, ws, keep)
    return "\n".join(lines)


def cmd_trades(cfg: Config, ledger: Ledger, args) -> str:
    """Trades and cash flows in a date window, read from the single append-only ledger.

    Default window: the ledger week containing --date (or today), Mon-Sun or Sun-Sat. Used for the
    weekly summary and the weekly PR body; it never writes anything.
    """
    if args.since or args.until:
        since = date.fromisoformat(args.since) if args.since else date.min
        until = date.fromisoformat(args.until) if args.until else date.max
        title = f"Trades {args.since or 'start'} to {args.until or 'today'}"
    else:
        ws = _week_start(cfg)
        since, until = week_bounds(date.fromisoformat(args.date) if args.date else date.today(), ws)
        title = f"Trades {since.isoformat()} ({since:%a}) to {until.isoformat()} ({until:%a}), week {week_branch(since, ws)}"
    inside = lambda d: since <= d <= until  # noqa: E731
    txs = sorted((t for t in ledger.transactions if inside(t.date)), key=lambda t: t.date)
    flows = sorted((f for f in ledger.cash_flows if inside(f.date)), key=lambda f: f.date)
    out = [f"### {title}", ""]
    if txs:
        rows = [[str(t.date), t.account, t.symbol, t.side, f"{t.shares:g}", f"{t.price:,.2f}" if round(t.price, 2) == t.price else f"{t.price:,.4f}",
                 _money(t.gross), _money(t.fees) if t.fees else "-",
                 _signed(t.realized_pnl) if t.side == "sell" else "-", t.note]
                for t in txs]
        out.append(_table(["Date", "Account", "Symbol", "Side", "Shares", "Price", "Amount", "Fees", "Realized (net)", "Note"], rows))
        buys = [t for t in txs if t.side == "buy"]
        sells = [t for t in txs if t.side == "sell"]
        out += ["", f"Buys: {len(buys)} for {_money(sum(t.gross for t in buys))} | "
                    f"Sells: {len(sells)} for {_money(sum(t.gross for t in sells))} | "
                    f"Fees: {_money(sum(t.fees for t in txs))}"]
    else:
        out.append("No trades.")
    out += ["", "#### Cash flows", ""]
    if flows:
        rows = [[str(f.date), f.account, f.type, _signed(f.amount), f.counterparty, f.note] for f in flows]
        out.append(_table(["Date", "Account", "Type", "Amount", "Counterparty", "Note"], rows))
    else:
        out.append("No cash flows.")
    count_interest = bool(cfg.rules.get("profit", {}).get("count_interest", False))
    r = realized_summary(ledger, since, until, count_interest)
    parts = [f"trades {_signed(r.trades)}", f"dividends {_signed(r.dividends)}"]
    if count_interest:
        parts.append(f"interest {_signed(r.interest)}")
    out += ["", f"**Realized in window: {_signed(r.broker_total)}** (" + ", ".join(parts) + ")"]
    return "\n".join(out)


COMMANDS = {
    "symbols": cmd_symbols, "table": cmd_table, "ranges": cmd_ranges, "portfolio": cmd_portfolio,
    "reconcile": cmd_reconcile, "realized": cmd_realized, "washsale": cmd_washsale,
    "plan": cmd_plan, "validate": cmd_validate, "week": cmd_week, "trades": cmd_trades,
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sd", description="stock-daily calculations")
    ap.add_argument("command", choices=sorted(COMMANDS))
    ap.add_argument("--ledger", help="ledger root (default: $STOCK_LEDGER_DIR or cwd)")
    ap.add_argument("--quotes", type=Path, help="quotes JSON")
    ap.add_argument("--slow", type=Path, help="slow-data JSON (default: <ledger>/cache/slow-data.json)")
    ap.add_argument("--plan", type=Path, help="order plan JSON")
    ap.add_argument("--symbol")
    ap.add_argument("--date", help="evaluate as of YYYY-MM-DD (default today)")
    ap.add_argument("--since")
    ap.add_argument("--until")
    args = ap.parse_args(argv)
    if args.command in ("table", "ranges", "portfolio", "plan") and not args.quotes:
        ap.error(f"{args.command} needs --quotes")
    if args.command == "plan" and not args.plan:
        ap.error("plan needs --plan")
    cfg = load_config(args.ledger)
    ledger = load_ledger(cfg.ledger_dir)
    print(COMMANDS[args.command](cfg, ledger, args))
    return 0


if __name__ == "__main__":
    sys.exit(main())
