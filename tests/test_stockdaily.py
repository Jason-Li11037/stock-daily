import json
import shutil
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins" / "stock-daily" / "skills" / "stock-daily" / "scripts"))

from stockdaily.cli import main  # noqa: E402
from stockdaily.config import load_config  # noqa: E402
from stockdaily.ledger import load_ledger  # noqa: E402
from stockdaily.market import Quote, Slow, buy_range, load_quotes, load_slow, slow_cache_is_stale  # noqa: E402
from stockdaily.plan import Order, simulate  # noqa: E402
from stockdaily.portfolio import build_portfolio, check_limits, realized_summary, reconcile_cost  # noqa: E402
from stockdaily.washsale import open_windows  # noqa: E402
from stockdaily.weeks import old_branches, parse_branch, prune_cutoff, trading_week, week_bounds, week_branch, weekly_report_path  # noqa: E402

TEMPLATE = ROOT / "templates" / "ledger"


@pytest.fixture
def ledger_root(tmp_path):
    dst = tmp_path / "ledger-repo"
    shutil.copytree(TEMPLATE, dst)
    return dst


@pytest.fixture
def ctx(ledger_root):
    cfg = load_config(ledger_root)
    led = load_ledger(cfg.ledger_dir)
    _, quotes = load_quotes(ledger_root / "cache" / "quotes.example.json")
    return cfg, led, quotes


RULES = load_config(TEMPLATE).rules


# ------------------------------------------------------------- buy ranges


def test_buy_range_uptrend_in_range():
    br = buy_range(Quote("X", 104, 100), Slow("X", sma50=105, sma200=98, target_mean=140), RULES)
    assert br.upper == pytest.approx(108.15)  # min(105*1.03, 140*0.85=119)
    assert br.lower == pytest.approx(95.06)   # 98*0.97
    assert br.status == "in_range" and not br.downtrend


def test_buy_range_target_caps_upper():
    br = buy_range(Quote("X", 90, 100), Slow("X", sma50=200, sma200=100, target_mean=150), RULES)
    assert br.upper == pytest.approx(127.5)  # 150*0.85 < 200*1.03
    assert br.lower == pytest.approx(97.0)   # 100*0.97
    assert br.status == "below_support"


def test_buy_range_downtrend_uses_sma50():
    br = buy_range(Quote("X", 95, 99), Slow("X", sma50=100, sma200=120, target_mean=130), RULES)
    assert br.downtrend
    assert br.lower == pytest.approx(93.0)
    assert br.status == "in_range"


def test_buy_range_no_range_and_no_data():
    # AAPL-like: target barely above price makes upper < lower
    br = buy_range(Quote("X", 349, 345), Slow("X", sma50=344.7, sma200=307.03, target_mean=349.49), RULES)
    assert br.status == "no_range"
    assert buy_range(Quote("Y", 1, 1), None, RULES).status == "no_data"


def test_buy_range_etf_without_target():
    br = buy_range(Quote("VOO", 665.46, 669.37), Slow("VOO", sma50=693.05, sma200=675.50), RULES)
    assert br.upper == pytest.approx(693.05 * 1.03)
    assert br.status == "in_range"


def test_slow_cache_staleness():
    monday = date(2026, 12, 7)
    assert not slow_cache_is_stale("2026-12-07", date(2026, 12, 9), [])
    assert slow_cache_is_stale("2026-12-04", monday, [])
    assert slow_cache_is_stale("2026-12-07", monday, ["NVDA"])
    assert slow_cache_is_stale("", monday, [])


def test_slow_cache_staleness_sunday_weeks():
    # Sunday-Saturday weeks: a Monday 2026-12-07 refresh is stale on Sunday 2026-12-13.
    assert slow_cache_is_stale("2026-12-07", date(2026, 12, 13), [], "sunday")
    assert not slow_cache_is_stale("2026-12-07", date(2026, 12, 13), [])
    assert not slow_cache_is_stale("2026-12-13", date(2026, 12, 19), [], "sunday")



def test_load_slow_ignores_macro_block(tmp_path):
    p = tmp_path / "slow-data.json"
    p.write_text(json.dumps({
        "as_of": "2026-12-07",
        "symbols": {"msft": {"sma50": 516.74, "sma200": 447.12, "pe": 23.5}},
        "macro": {"as_of": "2026-12-10", "policy_rate": "4.00-4.25", "regime": "base"},
    }))
    as_of, slow = load_slow(p)
    assert as_of == "2026-12-07"
    assert list(slow) == ["MSFT"] and slow["MSFT"].sma200 == 447.12

# -------------------------------------------------------------- ledger


def test_reconcile_template_is_balanced(ctx):
    cfg, led, _ = ctx
    checks = {c.account: c for c in reconcile_cost(cfg, led)}
    assert checks["main"].expected == 7500.00 and checks["main"].diff == 0
    assert checks["small"].expected == 750.00 and checks["small"].diff == 0


def test_realized_summary(ctx):
    _, led, _ = ctx
    r = realized_summary(led)
    assert r.trades == pytest.approx(-80.15)
    assert r.dividends == pytest.approx(0.10)
    assert r.total == pytest.approx(169.95)
    windowed = realized_summary(led, since=date(2026, 1, 4))
    assert windowed.trades == pytest.approx(19.95) and windowed.external == 0


def _add_interest(ledger_root, amount="1.25"):
    with open(ledger_root / "ledger" / "cash_flows.csv", "a") as f:
        f.write(f"2026-01-05,main,interest,{amount},broker,cash sweep\n")


def test_realized_interest_only_when_enabled(ledger_root):
    _add_interest(ledger_root)
    led = load_ledger(load_config(ledger_root).ledger_dir)
    off = realized_summary(led)
    on = realized_summary(led, count_interest=True)
    assert off.interest == 0 and off.total == pytest.approx(169.95)
    assert on.interest == pytest.approx(1.25) and on.total == pytest.approx(171.20)
    assert realized_summary(led, until=date(2026, 1, 4), count_interest=True).interest == 0


def test_cli_realized_reads_count_interest_rule(ledger_root, capsys):
    _add_interest(ledger_root)
    assert main(["realized", "--ledger", str(ledger_root)]) == 0
    assert "Interest" not in capsys.readouterr().out
    rules = ledger_root / "config" / "rules.toml"
    rules.write_text(rules.read_text().replace("count_interest = false", "count_interest = true"))
    assert main(["realized", "--ledger", str(ledger_root)]) == 0
    out = capsys.readouterr().out
    assert "Interest (cash / money market): +$1.25" in out and "+$171.20" in out


def test_wash_sale_windows(ctx):
    _, led, _ = ctx
    ws = open_windows(led, date(2026, 1, 5))
    assert [w.symbol for w in ws] == ["CCC"]
    assert ws[0].ends == date(2026, 2, 2)
    assert open_windows(led, date(2026, 2, 3)) == []


def test_portfolio_and_cash_like(ctx):
    cfg, led, quotes = ctx
    pf = build_portfolio(cfg, led, quotes)
    assert pf.total_value == pytest.approx(8275.00)
    assert pf.cash_like_value == pytest.approx(5010.00)
    # TBIL is cash-like, so it is exempt from the single-name cap
    assert check_limits(cfg, pf) == []


def test_cash_floor_breach(ctx):
    cfg, led, quotes = ctx
    cfg.rules["cash"]["min_cash_ratio"] = 0.5
    breaches = check_limits(cfg, build_portfolio(cfg, led, quotes))
    assert [b.rule for b in breaches] == ["cash_floor"]


def test_cash_floor_can_count_cash_like(ctx):
    cfg, led, quotes = ctx
    cfg.rules["cash"]["min_cash_ratio"] = 0.5
    cfg.rules["cash"]["floor_counts_cash_like"] = True
    pf = build_portfolio(cfg, led, quotes)
    assert pf.floor_cash == pytest.approx(pf.total_cash + 5010.00)
    assert pf.cash_ratio() == pytest.approx(pf.floor_cash / pf.total_value)
    assert check_limits(cfg, pf) == []


def test_plan_simulation_and_wash_warning(ctx):
    cfg, led, quotes = ctx
    orders = [Order("main", "TBIL", "sell", 20, 50.10), Order("main", "CCC", "buy", 5, 95)]
    res = simulate(cfg, led, quotes, orders, date(2026, 1, 5))
    cash_after = {a.account: a.stock_cash for a in res.after.accounts}
    assert cash_after["main"] == pytest.approx(1500 + 1002 - 475)
    assert any("WASH SALE" in w for w in res.warnings)
    # the input ledger is not mutated
    assert led.cash_for("main") == 1500.00


def test_plan_flags_loss_sale_and_rebuy_in_same_plan(ctx):
    cfg, led, quotes = ctx
    # BBB cost 100/share in "small"; selling at 90 is a loss, then the plan buys it back
    orders = [Order("small", "BBB", "sell", 2, 90), Order("small", "BBB", "buy", 1, 91)]
    res = simulate(cfg, led, quotes, orders, date(2026, 1, 5))
    assert any("sells BBB at a loss and buys it back" in w for w in res.warnings)


def test_plan_flags_buy_then_loss_sale_in_same_plan(ctx):
    cfg, led, quotes = ctx
    orders = [Order("small", "BBB", "buy", 1, 95), Order("small", "BBB", "sell", 3, 90)]
    res = simulate(cfg, led, quotes, orders, date(2026, 1, 5))
    assert any("buys BBB and then sells it at a loss" in w for w in res.warnings)


def test_plan_rejects_oversell(ctx):
    cfg, led, quotes = ctx
    with pytest.raises(ValueError):
        simulate(cfg, led, quotes, [Order("main", "AAA", "sell", 999, 100)], date(2026, 1, 5))


# ----------------------------------------------------------------- CLI


@pytest.mark.parametrize("cmd", ["validate", "symbols", "reconcile", "realized", "washsale"])
def test_cli_commands_run(ledger_root, cmd, capsys):
    assert main([cmd, "--ledger", str(ledger_root)]) == 0
    assert capsys.readouterr().out.strip()


def test_cli_quote_commands(ledger_root, capsys, tmp_path):
    q = str(ledger_root / "cache" / "quotes.example.json")
    for cmd in ("table", "ranges", "portfolio"):
        assert main([cmd, "--ledger", str(ledger_root), "--quotes", q]) == 0
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"orders": [{"account": "main", "symbol": "AAA", "side": "buy", "shares": 1, "price": 104}]}))
    assert main(["plan", "--ledger", str(ledger_root), "--quotes", q, "--plan", str(plan), "--date", "2026-01-05"]) == 0
    out = capsys.readouterr().out
    assert "Cash ratio" in out and "IN RANGE" in out


def test_validate_flags_bad_rows(ledger_root, capsys):
    with (ledger_root / "ledger" / "cash_flows.csv").open("a") as fh:
        fh.write("2026-01-06,main,withdrawal,500,bank,wrong sign\n2026-01-06,ghost,deposit,1,bank,\n")
    main(["validate", "--ledger", str(ledger_root)])
    out = capsys.readouterr().out
    assert "should be negative" in out and "unknown account 'ghost'" in out


def test_validate_flags_negative_deposit_and_shares(ledger_root, capsys):
    with (ledger_root / "ledger" / "cash_flows.csv").open("a") as fh:
        fh.write("2026-01-06,main,deposit,-50,bank,wrong sign\n")
    with (ledger_root / "ledger" / "positions.csv").open("a") as fh:
        fh.write("small,DDD,-1,10.00,2026-01-05,\n")
    main(["validate", "--ledger", str(ledger_root)])
    out = capsys.readouterr().out
    assert "deposit on 2026-01-06 should be positive" in out
    assert "negative shares or cost for small DDD" in out


def test_table_flags_held_symbol_missing_from_slow_cache(ledger_root, capsys):
    # Only held symbols and a benchmark that are all in the slow cache
    (ledger_root / "config" / "profile.toml").write_text('benchmark = ""\ncore_symbols = []\nwatchlist = ["AAA"]\n')
    slow = json.loads((ledger_root / "cache" / "slow-data.json").read_text())
    slow["as_of"] = date.today().isoformat()
    (ledger_root / "cache" / "slow-data.json").write_text(json.dumps(slow))
    q = str(ledger_root / "cache" / "quotes.example.json")
    main(["table", "--ledger", str(ledger_root), "--quotes", q])
    out = capsys.readouterr().out
    # TBIL is held but has no slow data, so the cache must be reported stale
    assert "SLOW CACHE STALE" in out and "TBIL" in out.split("missing:")[1]


# ----------------------------------------------------------------- weeks


@pytest.mark.parametrize("d, branch", [
    (date(2026, 12, 7), "20261207-20261213"),   # Monday
    (date(2026, 12, 13), "20261207-20261213"),  # Sunday
    (date(2026, 12, 14), "20261214-20261220"),
    (date(2026, 12, 30), "20261228-20270103"),  # crosses the year
])
def test_week_branch(d, branch):
    assert week_branch(d) == branch
    monday, sunday = week_bounds(d)
    assert monday.weekday() == 0 and (sunday - monday).days == 6


@pytest.mark.parametrize("d, branch", [
    (date(2026, 12, 13), "20261213-20261219"),  # Sunday starts the week
    (date(2026, 12, 12), "20261206-20261212"),  # Saturday ends the previous one
    (date(2026, 12, 16), "20261213-20261219"),
    (date(2026, 12, 30), "20261227-20270102"),  # crosses the year
])
def test_week_branch_sunday(d, branch):
    assert week_branch(d, "sunday") == branch
    start, end = week_bounds(d, "sunday")
    assert start.weekday() == 6 and (end - start).days == 6


def test_trading_week_and_report_path():
    # Mon-Fri inside the week, whichever day the week starts on.
    for ws in ("monday", "sunday"):
        assert trading_week(date(2026, 12, 16), ws) == (date(2026, 12, 14), date(2026, 12, 18))
    assert weekly_report_path(date(2026, 12, 13), "sunday") == "reports/weekly/2026-12-14_to_2026-12-18.md"
    assert weekly_report_path(date(2026, 12, 19), "sunday") == "reports/weekly/2026-12-14_to_2026-12-18.md"
    assert weekly_report_path(date(2026, 12, 13)) == "reports/weekly/2026-12-07_to_2026-12-11.md"


def test_bad_week_start():
    with pytest.raises(ValueError, match="week_start"):
        week_bounds(date(2026, 12, 13), "friday")


def test_parse_branch():
    assert parse_branch("20261207-20261213") == (date(2026, 12, 7), date(2026, 12, 13))
    for bad in ("main", "neo-test", "1207-1213", "20261332-20261340", "20261213-20261207", "HEAD"):
        assert parse_branch(bad) is None


def test_old_branches_keep_one_month():
    names = ["main", "20261130-20261206", "20261207-20261213", "20261213-20261219",
             "20261220-20261226", "20270103-20270109", "20270110-20270116"]
    # Sunday 2027-01-10, keep 4 earlier weeks: branches that start before 2026-12-13 go.
    today = date(2027, 1, 10)
    assert prune_cutoff(today, "sunday", 4) == date(2026, 12, 13)
    assert old_branches(names, today, "sunday", 4) == ["20261130-20261206", "20261207-20261213"]
    # A week earlier, 20261207-20261213 is still inside the month.
    assert old_branches(names, date(2027, 1, 9), "sunday", 4) == ["20261130-20261206"]
    assert old_branches(names, today, "sunday", 0) == []


def _git_init(root):
    import subprocess
    run = lambda *a: subprocess.run(["git", "-C", str(root), *a], check=True, capture_output=True)  # noqa: E731
    run("init", "-q", "-b", "main")
    run("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "base")
    return run


def test_cli_week_sunday_start_and_old_branches(ledger_root, capsys):
    run = _git_init(ledger_root)
    run("branch", "20261130-20261206")  # merged into main (same commit)
    run("checkout", "-q", "-b", "20261207-20261213")
    run("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "unmerged")
    run("checkout", "-q", "main")
    run("branch", "20270103-20270109")
    prof = ledger_root / "config" / "profile.toml"
    prof.write_text(prof.read_text().replace("weekly_branch = false", "weekly_branch = true")
                    .replace('week_start = "monday"', 'week_start = "sunday"').replace("keep_weeks = 0", "keep_weeks = 4"))
    assert main(["week", "--ledger", str(ledger_root), "--date", "2027-01-10"]) == 0
    out = capsys.readouterr().out
    assert "Week: 2027-01-10 (Sun) to 2027-01-16 (Sat)" in out and "Branch: 20270110-20270116\n" in out
    assert "Weekly report: reports/weekly/2027-01-11_to_2027-01-15.md" in out
    assert "Old branches (keep this week + 4 earlier; started before 2026-12-13):" in out
    assert "- 20261130-20261206 (local): merged into main - delete" in out
    assert "- 20261207-20261213 (local): NOT merged into main - keep, tell the user" in out
    assert "20270103-20270109" not in out


def test_cli_week_no_prune_by_default(ledger_root, capsys):
    prof = ledger_root / "config" / "profile.toml"
    prof.write_text(prof.read_text().replace("weekly_branch = false", "weekly_branch = true"))
    assert main(["week", "--ledger", str(ledger_root), "--date", "2027-01-10"]) == 0
    out = capsys.readouterr().out
    assert "Old branches" not in out and "Week: 2027-01-04 (Mon) to 2027-01-10 (Sun)" in out


def test_cli_trades_sunday_week(ledger_root, capsys):
    prof = ledger_root / "config" / "profile.toml"
    prof.write_text(prof.read_text().replace('week_start = "monday"', 'week_start = "sunday"'))
    # Sunday-Saturday week 2025-12-28 .. 2026-01-03: the 2026-01-04 (Sun) rows belong to the next week.
    assert main(["trades", "--ledger", str(ledger_root), "--date", "2026-01-02"]) == 0
    out = capsys.readouterr().out
    assert "Trades 2025-12-28 (Sun) to 2026-01-03 (Sat), week 20251228-20260103" in out
    assert "| 2026-01-03 | main | CCC | sell |" in out and "2026-01-04" not in out


def test_cli_week(ledger_root, capsys):
    assert main(["week", "--ledger", str(ledger_root), "--date", "2026-01-07"]) == 0
    out = capsys.readouterr().out
    assert "Branch: 20260105-20260111 (weekly_branch is off" in out and "Daily report: reports/daily/2026-01-07.md (new)" in out
    assert "Weekly report: reports/weekly/2026-01-05_to_2026-01-09.md" in out
    (ledger_root / "reports" / "daily" / "2026-01-07.md").write_text("x")
    prof = ledger_root / "config" / "profile.toml"
    prof.write_text(prof.read_text().replace("weekly_branch = false", "weekly_branch = true"))
    assert main(["week", "--ledger", str(ledger_root), "--date", "2026-01-07"]) == 0
    out = capsys.readouterr().out
    assert "Branch: 20260105-20260111\n" in out and "(exists - update it)" in out and "Slow cache:" in out


def test_cli_trades_defaults_to_this_week(ledger_root, capsys):
    # 2026-01-02 is in the week 2025-12-29 .. 2026-01-04 (crosses the year).
    assert main(["trades", "--ledger", str(ledger_root), "--date", "2026-01-02"]) == 0
    out = capsys.readouterr().out
    assert "week 20251229-20260104" in out
    assert "| 2026-01-03 | main | CCC | sell | 10 | 90.00 | $900.00 | $0.10 | -$100.10 |" in out
    assert "| 2026-01-04 | small | BBB | sell | 2 | 110.00 | $220.00 | $0.05 | +$19.95 |" in out
    assert "2025-12-20" not in out  # last week's buy is not in this week
    assert "Buys: 0 for $0.00 | Sells: 2 for $1,120.00 | Fees: $0.15" in out
    assert "| 2026-01-04 | small | deposit | +$30.05 | bank | salary |" in out
    # Same rules as `realized`: trades + dividends; deposits are not profit.
    assert "**Realized in window: -$80.05** (trades -$80.15, dividends +$0.10)" in out


def test_cli_trades_explicit_window_and_empty(ledger_root, capsys):
    assert main(["trades", "--ledger", str(ledger_root), "--since", "2025-12-01", "--until", "2025-12-31"]) == 0
    out = capsys.readouterr().out
    assert "Trades 2025-12-01 to 2025-12-31" in out
    assert "| 2025-12-20 | main | CCC | buy | 10 | 100.00 | $1,000.00 | - | - |" in out
    assert "No cash flows." in out
    assert main(["trades", "--ledger", str(ledger_root), "--date", "2026-03-04"]) == 0
    out = capsys.readouterr().out
    assert "No trades." in out and "No cash flows." in out and "Realized in window: $0.00" in out


def test_table_sorts_watchlist_by_day_pct(ledger_root, capsys, tmp_path):
    q = tmp_path / "quotes.json"
    q.write_text(json.dumps({"as_of": "2026-01-05T10:00:00-05:00", "quotes": {
        "AAA": {"price": 104.0, "prev_close": 100.0},   # held
        "TBIL": {"price": 50.10, "prev_close": 50.10},  # held
        "NVDA": {"price": 99.0, "prev_close": 100.0},   # -1%
        "MSFT": {"price": 105.0, "prev_close": 100.0},  # +5%
        "XOM": {"price": 101.0, "prev_close": 100.0},   # +1%
        "VOO": {"price": 110.0, "prev_close": 100.0},   # benchmark, +10%
    }}))
    assert main(["table", "--ledger", str(ledger_root), "--quotes", str(q)]) == 0
    rows = [line.split("|")[1].strip() for line in capsys.readouterr().out.splitlines()
            if line.startswith("| ") and not line.startswith("| Symbol")]
    syms = [r.replace("**", "").replace(" (held)", "") for r in rows]
    assert syms[:2] == ["AAA", "TBIL"]               # holdings first
    assert syms[2:5] == ["MSFT", "XOM", "NVDA"]      # watchlist by day %, high to low
    assert syms[-1] == "VOO"                         # benchmark last


# --- read-only broker guard hook (templates/ledger/.claude) ---

GUARD = TEMPLATE / ".claude" / "hooks" / "broker-readonly.sh"
ORDER_TOOLS = [
    "mcp__abc-123__place_equity_order",
    "mcp__abc-123__review_option_order",
    "mcp__abc-123__cancel_crypto_order",
    "mcp__abc-123__exercise_option",
    "mcp__abc-123__decline_trade_approval",
]
READ_TOOLS = ["mcp__abc-123__get_portfolio", "mcp__abc-123__preview_scan", "Bash"]


def _run_guard(tool):
    import subprocess

    out = subprocess.run(
        ["bash", str(GUARD)], input=json.dumps({"tool_name": tool}), capture_output=True, text=True, check=True
    ).stdout
    return json.loads(out) if out.strip() else None


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
@pytest.mark.parametrize("tool", ORDER_TOOLS)
def test_guard_denies_order_tools(tool):
    assert _run_guard(tool)["hookSpecificOutput"]["permissionDecision"] == "deny"


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
@pytest.mark.parametrize("tool", READ_TOOLS)
def test_guard_allows_read_tools(tool):
    assert _run_guard(tool) is None


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
@pytest.mark.parametrize("payload", ["", "not json", "{}"])
def test_guard_fails_closed_on_bad_input(payload):
    import subprocess

    out = subprocess.run(["bash", str(GUARD)], input=payload, capture_output=True, text=True, check=True).stdout
    assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_guard_fails_closed_without_jq(tmp_path):
    import os
    import subprocess

    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in ("cat",):
        (bindir / tool).symlink_to(shutil.which(tool))
    env = {**os.environ, "PATH": str(bindir)}
    bash = shutil.which("bash")
    r = subprocess.run([bash, str(GUARD)], input='{"tool_name": "mcp__x__place_equity_order"}',
                       capture_output=True, text=True, env=env)
    assert r.returncode == 2 and "read-only" in r.stderr


def test_guard_matcher_covers_order_tools():
    import re

    settings = json.loads((TEMPLATE / ".claude" / "settings.json").read_text())
    matcher = settings["hooks"]["PreToolUse"][0]["matcher"]
    assert all(re.fullmatch(matcher, t) for t in ORDER_TOOLS)
    assert not any(re.fullmatch(matcher, t) for t in READ_TOOLS)


# ------------------------------------------------------------- money flow

from stockdaily.flows import build_from_robinhood, flow_direction, stock_group, trend  # noqa: E402


def _weekly(closes, start=date(2026, 9, 14)):
    """Weekly bars from a list of closes; high/low 1% around the close."""
    from datetime import timedelta

    return [{"start": (start + timedelta(weeks=i)).isoformat(), "close": c, "high": c * 1.01, "low": c * 0.99}
            for i, c in enumerate(closes)]


def test_trend_returns_and_partial_week_ignored():
    bars = _weekly([100.0] * 9 + [80.0, 90.0, 95.0, 100.0])  # 13 completed weeks, last starts 2026-12-07
    bars.append({"start": "2026-12-14", "close": 1.0, "high": 1.0, "low": 1.0})  # partial current week
    t = trend("AAA", {"price": 110.0, "bars": bars}, date(2026, 12, 18))
    assert t.r1 == pytest.approx(10.0)            # vs 2026-12-07 week close 100
    assert t.r4 == pytest.approx(37.5)            # vs 80
    assert t.r13 == pytest.approx(10.0)           # vs the first bar, 100
    assert t.from_high == pytest.approx(0.0)      # price is the new high
    assert t.from_low == pytest.approx((110 / 79.2 - 1) * 100)
    short = trend("BBB", {"price": 10.0, "bars": _weekly([9.0, 10.0])}, date(2026, 12, 18))
    assert short.r1 is not None and short.r4 is None and short.r13 is None


def test_flow_direction_and_stock_groups():
    as_of = date(2026, 12, 18)
    bench = trend("SPY", {"price": 100.0, "bars": _weekly([100.0] * 13)}, as_of)       # flat
    up = trend("UP", {"price": 110.0, "bars": _weekly([100.0] * 13)}, as_of)           # +10 / +10
    down = trend("DN", {"price": 90.0, "bars": _weekly([100.0] * 13)}, as_of)          # -10 / -10
    mixed = trend("MX", {"price": 100.0, "bars": _weekly([120.0] + [90.0] * 12)}, as_of)  # 4w +11, 13w -17
    assert [flow_direction(t, bench) for t in (up, down, mixed)] == ["in", "out", "mixed"]
    assert stock_group(up, 10) == "leading"
    assert stock_group(mixed, 10) == "rebounding"     # 13w down, >= 10% off the low
    assert stock_group(down, 10) == "near lows"
    assert flow_direction(trend("X", {"price": 1.0, "bars": []}, as_of), bench) == "n/a"


def _rh_hist(symbols):
    return {"data": {"results": [
        {"symbol": s, "bars": [{"begins_at": b["start"] + "T00:00:00Z", "close_price": str(b["close"]),
                                "high_price": str(b["high"]), "low_price": str(b["low"])} for b in _weekly([100.0] * 13)]}
        for s in symbols]}}


def _rh_quote(sym, reg, ext, close=None, close_date="2026-12-18"):
    r = {"symbol": sym, "quote": {"last_trade_price": str(reg), "venue_last_trade_time": "2026-12-18T20:59:59.988644048Z",
                                  "last_non_reg_trade_price": str(ext), "venue_last_non_reg_trade_time": "2026-12-19T00:30:00.5Z"}}
    if close is not None:
        r["close"] = {"date": close_date, "price": str(close)}
    return r


def test_build_from_robinhood_prefers_close_then_newer_trade():
    quotes = {"data": {"results": [_rh_quote("AAA", 101, 103, close=101.5), _rh_quote("BBB", 50, 51),
                                    _rh_quote("CCC", 20, 21, close=19, close_date="2026-12-17")]}}
    data = build_from_robinhood([_rh_hist(["AAA", "BBB", "CCC", "ZZZ"])], [quotes], date(2026, 12, 18))
    syms = data["symbols"]
    assert syms["AAA"]["price"] == 101.5          # official close of as_of
    assert syms["BBB"]["price"] == 51.0           # extended-hours trade is newer
    assert syms["CCC"]["price"] == 21.0           # stale close ignored
    assert "ZZZ" not in syms                      # no quote, no row
    assert syms["AAA"]["bars"][0] == {"start": "2026-09-14", "close": 100.0, "high": 101.0, "low": 99.0}


def test_cli_flows_import_and_tables(ledger_root, tmp_path, capsys):
    from stockdaily.flows import DEFAULT_FLOWS, flow_symbols

    assert main(["flows", "--ledger", str(ledger_root)]) == 0
    assert "flows-import" in capsys.readouterr().out          # no file yet: tells how to build it
    main(["flows-symbols", "--ledger", str(ledger_root)])
    listed = capsys.readouterr().out.replace("\n", ",").split(",")
    assert listed[:5] == DEFAULT_FLOWS["indexes"] and "NVDA" in listed
    syms = flow_symbols(DEFAULT_FLOWS) + ["NVDA", "AMZN"]
    hist, quotes = tmp_path / "h.json", tmp_path / "q.json"
    hist.write_text(json.dumps(_rh_hist(syms)))
    quotes.write_text(json.dumps({"data": {"results": [_rh_quote(s, 100, 100, close=105) for s in syms]}}))
    assert main(["flows-import", "--ledger", str(ledger_root), "--rh-bars", str(hist), "--rh-quotes", str(quotes),
                 "--date", "2026-12-18"]) == 0
    assert (ledger_root / "cache" / "flows.json").exists()
    capsys.readouterr()
    assert main(["flows", "--ledger", str(ledger_root)]) == 0
    out = capsys.readouterr().out
    assert "#### Sectors" in out and "#### Relative strength" in out and "#### Watchlist groups" in out
    assert "| SPY | S&P 500 | +5.00% | +5.00% | +5.00% |" in out
    assert "| NVDA | +5.00% |" in out
    assert "GOOGL" in out.splitlines()[-1] and "NVDA" not in out.splitlines()[-1]
