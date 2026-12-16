# Ledger repo schema

The ledger is a **private** git repo, separate from this public skill. A runnable
example with fake data lives in `templates/ledger/`.

```
<ledger-root>/
├── CLAUDE.md                 # personal instructions (language, accounts, habits)
├── config/
│   ├── profile.toml          # language, watchlist, core symbols, style notes
│   ├── rules.toml            # cash floor, concentration, buy-range multipliers
│   └── accounts.toml         # accounts (last 4 digits only), margin buffer, notes
├── ledger/
│   ├── positions.csv         # CURRENT state, overwritten on each update
│   ├── cash.csv              # CURRENT stock cash per account
│   ├── anchors.csv           # append-only: confirmed account-cost anchors
│   ├── transactions.csv      # append-only: every fill
│   ├── cash_flows.csv        # append-only: transfers, deposits, dividends, interest
│   ├── snapshots.csv         # append-only: daily account values
│   └── external_realized.csv # realized totals from brokers before migration
├── cache/
│   ├── slow-data.json        # weekly SMA / targets / PE / earnings (committed)
│   └── quotes.json           # today's quotes (git-ignored)
├── notes/                    # free text: todo, funding, history
└── reports/{daily,weekly}/
```

Git history is the audit trail: overwrite current-state files, append to the rest.

## Files

### positions.csv
`account,symbol,shares,cost_basis,as_of,note` — `cost_basis` is total cash cost for the
position (not per share). One row per account+symbol.

### cash.csv
`account,stock_cash,as_of,note` — stock cash only (buying power − margin buffer). Excludes
any sub-account balances (e.g. prediction markets).

### anchors.csv
`date,account,cost,note` — account cost (stock cost + stock cash) confirmed by the user on
that date. Events dated on the anchor date are considered already included.

### transactions.csv
`date,account,symbol,side,shares,price,fees,realized_pnl,note` — `side` is `buy` or `sell`.
`realized_pnl` only on sells, **net of fees**. When a wash sale restates a loss, record
the tax-basis number and explain it in `note`.

### cash_flows.csv
`date,account,type,amount,counterparty,note` — `type` ∈ `deposit, withdrawal,
transfer_in, transfer_out, dividend, interest, adjustment`. `amount` is signed: positive
into the account, negative out of it.

### snapshots.csv
`date,account,stock_value,stock_cash,total_value,source,note`.

### external_realized.csv
`broker,realized_pnl,note` — one line per old broker.

## Formulas

- **Account cost (expected)** = latest anchor + Σ realized_pnl after it + Σ cash_flows
  after it.
- **Account cost (actual)** = Σ positions.cost_basis + cash.stock_cash.
  `sd.py reconcile` prints both and the difference.
- **Realized profit** = Σ sell realized_pnl + Σ dividends (+ external history for the
  all-time total). Interest rows (cash sweep, money market, broker cash interest) are added
  only when `rules.toml` has `[profit] count_interest = true`; they always count toward
  account cost.
- **Cash ratio** = Σ stock_cash / Σ (position market value + stock_cash). Cash-like ETFs
  are not cash, unless `rules.toml` has `[cash] floor_counts_cash_like = true`: then their
  market value is added to the numerator.
