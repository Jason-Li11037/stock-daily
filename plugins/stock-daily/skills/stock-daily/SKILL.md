---
name: stock-daily
description: "Daily US-stock workflow backed by a git ledger: pull quotes, today's market news, buy/sell analysis with rule-based buy ranges, update holdings/cost/realized profit, holdings overview, weekly summary. Use for: good morning / start today's task, pull data, quotes, news, buy/sell analysis, should I buy X, I bought/sold, transfer, update holdings, reconcile, my P&L, weekly summary. Chinese triggers: 早上好, 开始今天的任务, 拉数据, 看行情, 新闻, 买卖分析, 我买了/卖了, 转账, 更新持仓, 记账, 对账, 看持仓, 盈亏, 周总结."
---

# Stock Daily

One entry point, five modules. Pick the module from what the user says; **when the
request is vague or just starts the day, run the full flow**.

**News rule:** whenever module ① runs, module ② runs right after it, unless the user
explicitly says "quotes only / no news".

| User says | Run |
|---|---|
| good morning / start today / today's analysis / pull data (no detail) / skill invoked without arguments | light check → ① → ② → ③ |
| pull data / quotes | ① → ② |
| quotes only / no news | ① |
| news / what happened | ② |
| buy/sell analysis / should I buy X | ③ (run ① first if this conversation has no ① data) |
| I bought/sold… / transferred / update holdings / reconcile | ④ |
| holdings / cost vs price / my P&L | ⑤ |
| weekly summary | weekly summary (end of file) |

## Delegation: collector on a cheaper model

The light check, module ① and module ② are data gathering. When the `Agent` tool and the
plugin agent `stock-daily:collector` are available, hand them to it instead of running
them here. The collector runs on Sonnet, so the raw tool output stays out of this context:

1. Run `$SD week` and settle the git branch first (see "Git workflow").
2. Call `Agent` with `subagent_type: "stock-daily:collector"`, in the foreground. The prompt
   gives the ledger root (absolute path), the full `sd.py` path, the full path of this
   `SKILL.md` (in this skill's base directory), today's date, and the parts to run (for example "light check, ①, ②"). Add anything the user asked for, such
   as "refresh" or an extra symbol.
3. Read `cache/brief-YYYY-MM-DD.md`. Treat its numbers as this conversation's ① and ②
   data, with live cash from its light check. Do not fetch the same data again. Re-run an
   `sd.py` command here only when you need its output for ③ (for example `$SD plan`).
4. Do ③, the report, saving and committing here, as below. Write the ① and ② sections of
   the report from the brief, in `profile.language`.
   If the slow cache was refreshed, commit it as usual.

If the agent is not available or the brief is missing or incomplete, run the missing part
here as described below and say so in one line. Module ④ (ledger updates) and the weekly
summary always run in the main session; for the weekly summary the collector may gather the
money-flow data first (parts "flows", brief `cache/brief-YYYY-MM-DD-weekly.md`).

## 0. Shared rules

### Where things live
The **ledger root** is a separate, private git repo (see `reference/ledger-schema.md`).
Resolve it as: `$STOCK_LEDGER_DIR` → current working directory. It contains:

- `config/profile.toml` — output `language`, `benchmark`, `core_symbols`, `watchlist`,
  `data_sources`, `[style].notes` (the investor's standing preferences — obey them),
  holding-style `[classification]`.
- `config/rules.toml` — cash floor, cash-like ETFs, concentration limits, buy-range
  multipliers, wash-sale window, mover threshold, `[profit].count_interest` (whether cash /
  money-market interest counts as realized profit).
- `config/accounts.toml` — accounts, `last4`, `margin_buffer`, per-account `notes`.
- `ledger/*.csv` — positions, cash, anchors, transactions, cash_flows, snapshots,
  external_realized.
- `cache/slow-data.json` — weekly slow data. `cache/quotes.json` — today's quotes.
  `cache/flows.json` — weekly money-flow bars (git-ignored).
- `notes/` — free-text context (open items, funding, history). Read `notes/todo.md`.
- `reports/daily/`, `reports/weekly/` — saved reports.

Read the three config files once per conversation.

### Calculations
**Never do arithmetic in your head.** Every sum, difference, percentage, buy range,
cash ratio, concentration and wash-sale check goes through the bundled CLI:

```bash
SD="python3 <this skill's base directory>/scripts/sd.py"
$SD symbols                      # symbols to quote, in batches of <= 20
$SD table     --quotes cache/quotes.json
$SD ranges    --quotes cache/quotes.json
$SD portfolio --quotes cache/quotes.json
$SD plan      --quotes cache/quotes.json --plan /tmp/plan.json
$SD reconcile | $SD realized [--since D --until D] | $SD washsale [--symbol X] | $SD validate
$SD week                         # this week's branch name, today's report path, slow-cache status
$SD trades [--date D | --since D --until D]  # trades + cash flows table (default: this week)
$SD flows-symbols | $SD flows-import --rh-bars F.. --rh-quotes F.. | $SD flows  # weekly money flow
```

For anything the CLI does not cover, write a short Python snippet. Never mental math.

### Language and format
Reply in `profile.language`; keep code, tool arguments and file contents in English.
Lead with the conclusion; tables plus short sentences; no narration of the process.

### Accounts
Call the broker's account list first. Map broker accounts to `accounts.toml` by
last 4 digits. Only ever show the last 4 digits. Respect each account's `notes`
(for example: a prediction-market sub-account is not visible to the broker tools and
is tracked separately, never counted as investment capital or profit).

### Data sources
Follow `profile.data_sources` in order (typically Robinhood MCP → yfinance MCP → FMP).
Known limits: FMP free tier lacks some symbols and batch quotes — do not retry.
Web search is only for news and explaining unusual moves. If every source fails, reuse
data already in this conversation, mark its timestamp, and make no further calls.

### Read-only broker access — hard rule
Only call read tools (`get_*`). **Never** call `place_*`, `review_*`, `cancel_*`,
`exercise_*` or any other order-entry tool. The user places every order personally.

### Price timing
From the quote, use whichever of last regular / last extended-hours trade has the newer
timestamp. Day % uses the **split-adjusted** previous close. On weekends or premarket,
label prices "as of <date> close".

### Saving tokens
Reuse data already fetched in this conversation unless the user says "refresh".
Fast data (quotes) every time, one batched call (≤ 20 symbols per call).
Slow data (SMAs, targets/ratings, PE, earnings dates) once per week via the cache.
Tax lots only when module ④ needs them.

### Symbol list
`$SD symbols` = current holdings + `core_symbols` + `watchlist` + `benchmark`.
`core_symbols` are always included. Sold-out symbols stay on the watchlist.

## Light check (full flow only)

For every account, fetch portfolio and positions in parallel and compare **share counts
and stock cash** with `ledger/positions.csv` and `ledger/cash.csv`
(stock cash = buying power − `margin_buffer`).
- Match: one line "Holdings match the ledger ✅".
- Mismatch: list the differences, suggest running ④, and use live broker data for ③.
  Do not edit the ledger here.

## ① Market data

1. **Slow cache.** Read `cache/slow-data.json` (`$SD week` says whether it is stale). Refresh
   at most once per ledger week (Monday-Sunday, or Sunday-Saturday with
   `[git] week_start = "sunday"`): when it is older than the week's first day, missing a symbol, or the user says "refresh" (only fetch missing
   symbols when that is the only problem):
   - analyst ratings for all symbols in one call → `target_mean`, buy/hold/sell;
   - SMA 50 and 200 (daily, latest; start 7 days back), ≤ 10 symbols per call;
   - Forward PE from yfinance `get_stock_info` (`forwardPE` only) when available,
     otherwise broker fundamentals PE with `"pe_type": "TTM"`;
   - earnings calendar for the next 31 days (filter in Python to our symbols).
   Write the merged result back to `cache/slow-data.json` (`as_of` = today).
2. **Quotes.** One batched quote call. Write `cache/quotes.json`:
   `{"as_of": "...", "quotes": {"SYM": {"price": ..., "prev_close": <adjusted>}}}`.
3. **Output** `$SD table --quotes cache/quotes.json`: holdings first, then the watchlist
   sorted by Day % from highest to lowest, benchmark last; keep that order in the report; columns Symbol | Price | Day % | PE | Target | Upside | Ratings,
   followed by the movers line (±`movers.threshold_pct`). No SMA columns in this table.

## ② Today's news

1. In one turn, send 4 web searches in parallel (use the real date):
   - "stock market today {Month D, YYYY}" (extended mode — standard often returns
     the same day in past years)
   - "{core symbol} AI chip stocks news {Month D, YYYY}"
   - "{held or moving symbols} stock news {Month D, YYYY}" (if no stock holdings, use the
     watchlist names that reported earnings last night)
   - "oil energy stocks news {Month D, YYYY}"
2. **Check dates.** Keep only articles from today or the previous trading day. Open at
   least one same-day market wrap with a fetch to confirm index moves, yields and oil.
   If results are all stale, run one more extended search instead of padding.
3. For held symbols moving ≥ the mover threshold, find the cause (yfinance news, else one
   web search).
4. This week's risk events: CPI, PCE, FOMC, payrolls, and earnings for holdings and
   watchlist (from the slow cache). Search "economic calendar week of {date}" once a week.
   Only list confirmed dates.
5. **Macro dashboard.** Every full flow, one small table on where rates stand:
   - Policy rate range, with the date and direction of the last FOMC decision and the
     median dot-plot path for next year.
   - 10-year and 2-year Treasury yields: fresh each run, from the market wrap opened in
     step 2 (say which source and time).
   - Latest CPI: month, headline y/y, core m/m and core y/y, against the consensus.
   - Next CPI and next FOMC date (confirmed dates only).
   Policy rate, dot plot, CPI and the next dates change rarely: keep them in
   `cache/slow-data.json` under `"macro"` and refresh them only when an FOMC decision or a
   CPI release has happened since `macro.as_of` (or when `as_of` is before the first day of
   this week). Then label the **regime**, citing the numbers that decided it:
   - **hawkish**: core CPI m/m ≥ 0.4%, or the 10-year ≥ 5.0%, or the median dot projects further hikes;
   - **dovish**: core CPI m/m ≤ 0.2% for the last two releases and the 2-year falling, or
     the FOMC signals a pause or cuts;
   - **base**: anything else.
6. Stocks and sectors only. Politics only if the user asks or it directly explains a move.
7. Output: the macro dashboard (Item | Value | Note) with the regime line; 3–6 headlines,
   one line each: event → which symbols → bullish/bearish/neutral; a risk-event table
   (Date | Event | Affected); a **Sources** list as [title](URL).

## ③ Buy/sell analysis

Requires ① data and live broker cash.

**Ideal buy range** — `$SD ranges --quotes cache/quotes.json` (formula in
`rules.toml [buy_range]`): upper = min(SMA50×1.03, target×0.85) (ETFs: SMA50×1.03);
lower = SMA200×0.97, or SMA50×0.93 when SMA50 < SMA200×0.98 (downtrend → "small
tranches only"). Status: below support / in range / high, wait for pullback / no range.

**Rates regime** (from the ② macro dashboard) sets the pace:
- base: tranches as usual;
- hawkish: slower tranches, keep more cash-like, names with PE > 40 small only;
- dovish: later tranches may come earlier, after the next event gate.
For names in range, compare the earnings yield (1/PE) with the 10-year yield in a Python
snippet. Below the 10-year means the price leans on future growth, so say that in the
valuation line.

**Per symbol**
- Holdings: one line each on fundamentals, valuation, technicals (cite SMA50/200),
  risk, then range status.
- Watchlist: the four dimensions only for names **in range** or **moving ≥ threshold**;
  everything else one line (range + status). If the user asks for "all", give every
  symbol an action and trigger price.

**Suggestions** — must cite current holdings and live cash.
- Each line: account, symbol, buy/sell, shares, limit range, dollar amount. Default to
  2–3 tranches gated on events (payrolls, CPI, FOMC, big earnings).
- Write the plan to `/tmp/plan.json` and run `$SD plan`. Report cash after per account
  and the combined cash ratio. **Never suggest anything that breaks the cash floor.**
  Cash-like ETFs (`rules.cash.cash_like_symbols`) are the safety cushion and the first
  source of funds for buys. With `rules.cash.floor_counts_cash_like = true` the floor
  counts cash plus these ETFs (the `plan` and `portfolio` lines say which); buys still
  need real cash, so selling cash-like ETFs comes first when stock cash runs short.
- No leverage: `margin_buffer` inside buying power is not cash.
- Sells/trims: show bull and bear cases side by side; the user decides. Follow
  `profile.style.notes` (e.g. do not push selling on technicals alone).
- Wash sale: run `$SD washsale`; flag any buy inside an open window, and before any
  loss sale check buys in the last 30 days (all accounts) and warn not to re-buy for 30 days.
- Concentration limits from `rules.toml` — the plan output lists breaches.
- On weekends/premarket, give an order plan for the next session.
- Last line: analysis only; the user places all orders.

## ④ Update holdings, cost, realized profit

1. Read `ledger/*.csv`, `notes/todo.md`.
2. Per account, in parallel: portfolio, positions, orders since the last ledger update,
   realized P&L since the last ledger update.
3. Tax lots only for new symbols, symbols with wash-sale lots, or missing average cost.
   Shares transferred between accounts can show empty lots while syncing — keep the
   ledger cost and mark "lots syncing".
4. Cash priority: user's stated number or screenshot > buying power − `margin_buffer` >
   the portfolio `cash` field (lags; may include sub-accounts).
5. Draft the ledger changes:
   - `transactions.csv`: one row per fill; sells carry `realized_pnl` **net of fees**
     (broker realized gain − fees).
   - `cash_flows.csv`: deposits/withdrawals/transfers (signed), dividends, interest.
     Transfers and deposits are never profit. Dividends count as realized profit;
     interest is recorded but not counted as trading profit.
   - `positions.csv` and `cash.csv`: overwrite to the new current state.
   - `anchors.csv`: only when the user confirms a new anchor number.
   - `snapshots.csv`: append today's per-account value.
6. Run `$SD validate`, `$SD reconcile`, `$SD realized`. Output:
   per-account table Symbol | Shares | Cost | Value | Unrealized | Check ✅/❌; cash and
   whether account cost is a whole number; realized detail and totals; a list of
   differences, each with a likely cause (dividends and broker interest are common).
   Ask only about differences you cannot explain.
7. **Write and commit only after the user has stated the trade or confirmed the
   reconciliation.** Commit in the ledger repo:
   `git add ledger notes && git commit -m "ledger: YYYY-MM-DD <summary>"` (on the week branch,
   see "Git workflow").
   Update `notes/todo.md` (close finished items). Never invent numbers; the broker's
   official figures are final.

## ⑤ Holdings overview (read-only)

1. Fetch portfolio + positions for every account and one batched quote; write
   `cache/quotes.json`.
2. Cost: broker average cost × shares when present; otherwise ledger cost, marked †.
   Note tax-basis vs cash-basis differences (wash sales) in one line under the table.
3. `$SD portfolio --quotes cache/quotes.json` → per-account tables sorted by value,
   subtotal line per account, all-accounts line with today's P&L and cash ratio vs floor.
   Label price timing (premarket / intraday / as of close).
4. If shares or cash differ from the ledger, list them and suggest ④. This module never
   edits the ledger and gives no buy/sell advice.

## Dates

Every date written anywhere carries its year: report text and tables, risk-event tables,
wash-sale windows, notes, ledger `note` fields, file names, branch names and commit
messages. Write `YYYY-MM-DD`, with the weekday in parentheses when useful
(`2026-12-09（周三）` / `2026-12-09 (Wed)`); ranges as `2026-12-01 to 2026-12-07`.
Never write `12/9`, `12-09` or `1207` alone. Months take a year too (`Oct 2026`).

## Saving reports

One file per day. After a full-flow run, save the answer to `reports/daily/YYYY-MM-DD.md`.
If the flow runs again the same day, **rewrite that same file** with the latest data so it
reads as one report for the day (git keeps the earlier version); never add `-2` files.
Commit `report: YYYY-MM-DD` the first time and `report: YYYY-MM-DD (update HH:MM ET)` after.
When the slow cache was refreshed, commit it separately: `cache: slow data <week branch>`.

## Git workflow (ledger repo)

Run `$SD week` at the start of a full flow, before anything is written. When
`profile.toml` has `[git] weekly_branch = true`:

1. `git fetch`. The target branch is the `Branch:` line (`YYYYMMDD-YYYYMMDD`: Monday-Sunday by
   default, Sunday-Saturday with `[git] week_start = "sunday"`, so the new branch opens on Sunday).
2. Already on it: continue. It exists locally or on origin: check it out (pull with
   `--ff-only`). Otherwise create it from an up-to-date `main`. If last week's branch still
   has commits that are not on `main`, tell the user and offer to finish its PR first;
   do not stack weeks without asking.
3. Every commit of the week (reports, slow cache, ledger updates) goes on this branch.
   Push after each commit: `git push -u origin <branch>`.
4. Open the PR to `main` after the weekly summary (or at the first run of the next week),
   titled `Week <branch>`, with the weekly summary (including the `$SD trades` table) as its body. Merge only when the user
   says so, by fast-forward: `git checkout main && git merge --ff-only <branch> &&
   git push origin main` (no merge commit).
5. Old branches: with `[git] keep_weeks = N`, `$SD week` lists week branches older than this
   week plus N earlier ones (N = 4 keeps about a month). Delete each line marked
   "merged into main - delete": `git branch -d <b>` and `git push origin --delete <b>` (only
   where it lists local / origin); `-d` refuses unmerged work, never force it. For a line marked
   "NOT merged", delete nothing and tell the user. Say which branches were deleted.

With `weekly_branch = false`, commit to the current branch.

## Weekly summary (user asks, or after Friday close)

Four parts:
1. Tech and energy trend: 5-day closing table (daily historicals) + sector narrative.
2. **Money flow and rotation** (see below): where money moved this week, this month and
   this quarter.
3. News direction: the core storylines + one-line takeaway.
4. Upcoming risk events in near / mid / far tiers with exact dates.

### Money flow and rotation
Data (the collector can do steps 1–3 with the part "flows"):
1. `$SD flows-symbols` lists the flow ETFs (`profile.toml [flows]`, defaults: index and style,
   the 11 sectors plus semiconductors and software, long Treasuries, high yield, gold, oil)
   followed by the watchlist. Fetch **weekly** bars (`interval: "week"`, start 16 weeks back)
   for all of them in one historicals call (up to 75 symbols), and quotes in batches of ≤ 20.
   Save the raw results to files.
2. `$SD flows-import --rh-bars <files> --rh-quotes <files> --date <as_of>` writes
   `cache/flows.json` (git-ignored). Prices are the official close of `as_of` when the quote
   has it. With another data source, write `cache/flows.json` in the shape `flows.py` documents.
3. `$SD flows` prints the tables: indexes and style, sectors sorted by 13-week return with a
   Flow column (in / out / mixed against the first index), havens and credit, relative-strength
   pairs and the watchlist grouped as leading / rebounding / mixed / near lows. Paste them.
4. Fund-flow news, in one turn: "fund flows week ended {date} LSEG Lipper" (extended),
   "money market fund assets ICI {Month YYYY}", and "sector rotation stocks {Month D, YYYY}"
   (extended). Keep only figures with a stated week-ending date; say which week each covers.
   Skip any survey or report you cannot date to the current month.

Write-up: the tables (sectors and watchlist groups at least), a short flow-data table
(Date | Data | Source), then 3–5 lines: where money is going and leaving, whether the moves
are broad (equal weight vs cap weight, credit spreads) or a few large names, rotation inside
themes (for example AI chips vs memory vs software), and what it means for the plan under the
current rate regime. Label it analysis; the tables are facts, the takeaway is interpretation.

### Trades and saving
Then this week's trades: paste `$SD trades` (table of trades and cash flows for the ledger week
with the week's realized profit, same rules as `realized`) and the running total
(`$SD realized`). Save to the `Weekly report:` path from `$SD week`
(`reports/weekly/YYYY-MM-DD_to_YYYY-MM-DD.md`, Monday to Friday) and commit.

Trades live only in the single append-only `ledger/transactions.csv`; never create
per-week CSV copies. The weekly table is generated from it each time.
