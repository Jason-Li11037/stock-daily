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

## Branch workflow
- Every change goes to `neo-test` first; never commit straight to `main`.
  Start with `git checkout neo-test && git pull --ff-only`. If `main` has moved ahead
  (for example a merge on the GitHub website), fast-forward first: `git merge --ff-only origin/main`.
- Commit and push to `neo-test`. CI runs on every push to `neo-test` and on PRs.
- Before merging, the change can be tried from the private ledger with this checkout's
  `sd.py` and `SKILL.md` (the installed plugin still serves `main`).
- When ready, open a PR `neo-test` -> `main` (what changed and why). Merge only when Jason
  says so, by fast-forward: `git checkout main && git merge --ff-only neo-test && git push origin main`.
  Keep `neo-test`; do not delete it.
- Bump the version (`plugins/stock-daily/.claude-plugin/plugin.json` and `pyproject.toml`)
  in the change itself. After the merge Jason runs
  `claude plugin marketplace update jason-stock-tools` and
  `claude plugin update stock-daily@jason-stock-tools`, then restarts.
- Commit as `Jason-Li11037@users.noreply.github.com`. No AI attribution in commits, PRs or files.
