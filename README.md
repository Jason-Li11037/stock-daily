# stock-daily

A Claude Code plugin for a **rule-based daily US-stock workflow**, with every number
computed by a small, tested Python CLI and every position kept in a **private git ledger**.

> Built because asking an LLM for "buy/sell ideas" gives answers you can't audit.
> Here the model fetches data and writes the narrative; the rules and the arithmetic
> live in code you can read, test and version.

## What it does

| Module | Trigger | Output |
|---|---|---|
| Light check | "good morning" | broker holdings vs ledger, diff list |
| ① Market data | "pull data" | quote table (price, day %, PE, target, upside, ratings) + movers |
| ② News | runs after ① | 3–6 dated headlines → affected symbols, risk-event calendar, sources |
| ③ Buy/sell analysis | "should I buy X" | ideal buy range per symbol, sized orders checked against the cash floor, concentration limits and wash-sale windows |
| ④ Ledger update | "I bought…" | CSV ledger rows, cost reconciliation, realized profit, git commit |
| ⑤ Holdings | "my P&L" | per-account cost / value / unrealized / today / weight |
| Weekly summary | "weekly summary" | 5-day trend, news direction, upcoming risks, weekly realized P&L |

Broker access is **read-only by design**: the skill never calls order-entry tools.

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

## The rules (all configurable in `config/rules.toml`)

- **Ideal buy range**: upper = min(SMA50 × 1.03, analyst target × 0.85); lower = SMA200 × 0.97.
  In a downtrend (SMA50 < SMA200 × 0.98) the lower bound becomes SMA50 × 0.93 and
  buying is limited to small tranches.
- **Cash floor**: pure cash ≥ 10% of total value. T-bill ETFs are a cushion, not cash.
- **Concentration**: ≤ 15% per name; configurable group caps (e.g. AI chips ≤ 18%).
- **Wash sale**: 30-day windows across all accounts, checked before every suggestion.

## Quick start

```bash
# 1. Install the plugin in Claude Code
claude plugin marketplace add Jason-Li11037/stock-daily
claude plugin install stock-daily@jason-stock-tools

# 2. Create your private ledger from the template
cp -r <this repo>/templates/ledger ~/my-stock-ledger
cd ~/my-stock-ledger && git init && git add . && git commit -m "init ledger"
#    edit config/*.toml and ledger/*.csv, then push to a PRIVATE GitHub repo

# 3. Run Claude Code inside the ledger and say "good morning"
claude
```

Try the CLI on the fake template:

```bash
cd templates/ledger
python3 ../../plugins/stock-daily/skills/stock-daily/scripts/sd.py reconcile
python3 ../../plugins/stock-daily/skills/stock-daily/scripts/sd.py portfolio --quotes cache/quotes.example.json
```

Ledger file formats: [`reference/ledger-schema.md`](plugins/stock-daily/skills/stock-daily/reference/ledger-schema.md).

## Development

```bash
python3 -m pytest           # standard library only, Python 3.11+
claude plugin validate .
```

## Disclaimer

For personal research and record keeping. Not investment advice. You place your own orders.

## License

MIT
