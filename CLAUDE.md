# stock-daily (public repo) — developer notes

- This repo holds only generic code and the skill. **Never commit real positions,
  balances, account numbers or trades here** — those live in the private ledger repo.
- Layout: `.claude-plugin/marketplace.json` (marketplace) →
  `plugins/stock-daily/` (plugin) → `skills/stock-daily/` (SKILL.md + `scripts/`).
- `scripts/stockdaily/` is standard-library only (Python 3.11+). Keep it that way so the
  skill runs anywhere without installs.
- Every calculation the skill reports must come from `sd.py`; add a command + test
  instead of asking the model to do arithmetic.
- Run `python3 -m pytest` and `claude plugin validate .` before committing.
- `templates/ledger/` is fake data used by the tests and as a starting point for a
  private ledger. Keep it balanced (`sd.py reconcile` must show OK).
