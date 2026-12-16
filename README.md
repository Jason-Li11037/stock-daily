# stock-daily

A Claude Code plugin for a **rule-based daily US-stock workflow**. The model fetches data
and writes the narrative; every number it reports comes from a small, tested Python CLI,
and every position lives in a **private git ledger**.

[![tests](https://github.com/Jason-Li11037/stock-daily/actions/workflows/tests.yml/badge.svg)](https://github.com/Jason-Li11037/stock-daily/actions/workflows/tests.yml)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB)
![dependencies: none](https://img.shields.io/badge/dependencies-standard%20library%20only-brightgreen)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow)

> Asking an LLM for "buy/sell ideas" gives answers you can't audit. Here the rules and the
> arithmetic live in code you can read, test and version, and the model is never allowed to
> do math in its head or to place an order.

## Highlights

- **LLM for judgment, code for numbers.** `SKILL.md` routes each request to a module and
  requires every sum, percentage, buy range and limit check to go through `sd.py`.
- **Risk rules enforced before any suggestion.** A proposed order plan is simulated against
  the ledger: cash floor, per-name and per-group concentration caps, and wash-sale windows
  (including a loss sale and re-buy inside the same plan).
- **Auditable bookkeeping.** Account cost is reconciled against confirmed anchors
  (`anchor + realized + cash flows = positions + cash`), and every ledger change is a git commit.
- **Read-only by design.** The skill may only call the broker's `get_*` tools; order entry
  is forbidden in the instructions and left to the user. The ledger template also ships a
  `PreToolUse` hook that denies any `place_*` / `review_*` / `cancel_*` / `exercise_*` MCP call,
  in the main session and in subagents.
- **Two models.** A `collector` subagent on Sonnet gathers quotes, news and macro numbers
  into a facts-only brief; the main session reads the brief and does the analysis. Raw tool
  output never enters the main model's context.
- **No installs.** The CLI is standard-library Python, so the skill runs anywhere Claude Code does.

## What it does

| Module | Trigger | Output |
|---|---|---|
| Light check | "good morning" | broker holdings vs ledger, diff list |
| ① Market data | "pull data" | quote table (price, day %, PE, target, upside, ratings) + movers |
| ② News | runs after ① | macro dashboard (policy rate, yields, CPI, rates regime), 3–6 dated headlines → affected symbols, risk-event calendar, sources |
| ③ Buy/sell analysis | "should I buy X" | ideal buy range per symbol, sized orders checked against the cash floor, concentration limits and wash-sale windows |
| ④ Ledger update | "I bought…" | CSV ledger rows, cost reconciliation, realized profit, git commit |
| ⑤ Holdings | "my P&L" | per-account cost / value / unrealized / today / weight |
| Weekly summary | "weekly summary" | 5-day trend, money flow and sector rotation, news direction, upcoming risks, weekly realized P&L |

Chinese triggers (早上好, 拉数据, 我买了…) work too; the reply language is set per ledger.

## Architecture

```
┌──────────────────────────────┐        ┌──────────────────────────────┐
│ stock-daily (this repo)      │        │ your-ledger (PRIVATE repo)   │
│ public                       │        │                              │
│  SKILL.md   workflow rules   │ reads  │  config/  profile, rules,    │
│  sd.py      calculations     │───────▶│           accounts (last 4)  │
│  templates/ fake example     │        │  ledger/  positions, trades, │
└──────────────────────────────┘        │           cash flows, …      │
            ▲                           │  reports/ daily & weekly     │
            │ data via MCP              └──────────────────────────────┘
   Robinhood MCP · yfinance · web search          ▲ git commit per update
```

- **Public repo** = reusable logic. No personal data, ever.
- **Private repo** = your numbers. Git history is the audit trail.

## Example

Output of the CLI on the fake ledger in [`templates/ledger`](templates/ledger)
(prices as of 2026-01-05). The model pastes these tables into its answer.

`sd.py ranges` gives the ideal buy range for each symbol:

| Symbol | Price | SMA50 (vs) | SMA200 (vs) | Range | Status |
|---|---|---|---|---|---|
| AAA | 104.00 | 105.00 (-1.0%) | 98.00 (+6.1%) | 95.06-108.15 | IN RANGE |
| TBIL | 50.10 | - | - | - | no SMA data |
| BBB | 95.00 | 100.00 (-5.0%) | 120.00 (-20.8%) | 93.00-103.00 | downtrend, small tranches only; IN RANGE |

`sd.py reconcile` checks that the books balance:

| Account | Anchor date | Anchor | +Realized | +Flows | Expected | Actual (ledger) | Diff |
|---|---|---|---|---|---|---|---|
| main | 2026-01-02 | $7,600.00 | -$100.10 | +$0.10 | $7,500.00 | $7,500.00 | OK |
| small | 2026-01-02 | $700.00 | +$19.95 | +$30.05 | $750.00 | $750.00 | OK |

`sd.py plan` checks a proposed plan (sell 20 TBIL, buy 5 CCC) before it is suggested:

```
Cash ratio: 21.15% -> 27.52% (floor 10%)
No limit breaches after plan.
Warnings:
- WASH SALE: buying CCC before 2026-02-02 re-opens the 2026-01-03 loss of -$100.10 (main)
```

## The rules (all configurable in `config/rules.toml`)

- **Ideal buy range**: upper = min(SMA50 × 1.03, analyst target × 0.85); lower = SMA200 × 0.97.
  In a downtrend (SMA50 < SMA200 × 0.98) the lower bound becomes SMA50 × 0.93 and
  buying is limited to small tranches.
- **Cash floor**: pure cash ≥ 10% of total value. T-bill ETFs are a cushion, not cash, unless
  `floor_counts_cash_like = true` makes the floor count them.
- **Concentration**: ≤ 15% per name; configurable group caps (e.g. AI chips ≤ 18%).
- **Wash sale**: 30-day windows across all accounts, checked before every suggestion.

## Weekly git workflow (optional)

With `[git] weekly_branch = true` in `config/profile.toml`, every ledger commit of a
week lands on a branch named after the week with years (`20261207-20261213`), and the week is
merged back to `main` through a pull request whose body is the weekly summary. Weeks run
Monday-Sunday, or Sunday-Saturday with `week_start = "sunday"` (the new branch opens on Sunday).
`sd.py week` prints the branch name, today's report path and whether the weekly slow-data cache
is due. With `keep_weeks = 4` it also lists week branches older than about a month and whether
each is fully merged into `main`; merged ones can be deleted, unmerged ones are kept.
A second run on the same day updates that day's report instead of adding a new file.

Trades stay in one append-only `ledger/transactions.csv` (no per-week CSV files to merge).
`sd.py trades` prints the week's trades, cash flows and realized profit from it; that table
goes into the weekly report and the PR body, and the PR diff shows exactly the week's rows.

## Quick start

```bash
# 1. Install the plugin in Claude Code
claude plugin marketplace add Jason-Li11037/stock-daily
claude plugin install stock-daily@jason-stock-tools

# 2. Create your private ledger from the template
git clone https://github.com/Jason-Li11037/stock-daily.git
cp -r stock-daily/templates/ledger ~/my-stock-ledger
cd ~/my-stock-ledger && git init && git add . && git commit -m "init ledger"
#    edit config/*.toml and ledger/*.csv, then push to a PRIVATE GitHub repo

# 3. Run Claude Code inside the ledger and say "good morning"
claude
```

Try the CLI on the fake template:

```bash
cd stock-daily/templates/ledger
python3 ../../plugins/stock-daily/skills/stock-daily/scripts/sd.py reconcile
python3 ../../plugins/stock-daily/skills/stock-daily/scripts/sd.py portfolio --quotes cache/quotes.example.json
```

Ledger file formats: [`reference/ledger-schema.md`](plugins/stock-daily/skills/stock-daily/reference/ledger-schema.md).

## Repository layout

```
.claude-plugin/marketplace.json        plugin marketplace entry
plugins/stock-daily/
  agents/collector.md                  Sonnet subagent: light check, quotes, news -> brief
  skills/stock-daily/SKILL.md          workflow the model follows (modules, hard rules)
  skills/stock-daily/scripts/sd.py     CLI entry point
  skills/stock-daily/scripts/stockdaily/
    market.py      quotes, slow-data cache, buy ranges
    portfolio.py   valuation, cash floor, concentration, realized profit, reconciliation
    plan.py        order-plan simulation and wash-sale warnings
    washsale.py    open wash-sale windows
    ledger.py      CSV ledger loader
templates/ledger/                      fake example ledger (also the test fixture)
  .claude/                             read-only broker guard hook for the ledger repo
tests/                                 pytest suite
```

## Development

```bash
python3 -m pytest           # standard library only, Python 3.11+
claude plugin validate .
```

CI runs the tests on Python 3.11–3.13 and checks that the example ledger still validates
and reconciles.

## Disclaimer

For personal research and record keeping. Not investment advice. You place your own orders.

## License

MIT
