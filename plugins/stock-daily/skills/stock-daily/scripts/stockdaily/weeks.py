"""Calendar helpers for the ledger's git workflow: one branch per week.

The week starts on Monday (default) or Sunday, set by `[git] week_start` in profile.toml.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

WEEK_STARTS = {"monday": 0, "sunday": 6}
_BRANCH = re.compile(r"^(\d{8})-(\d{8})$")


def _start_index(week_start: str) -> int:
    try:
        return WEEK_STARTS[week_start]
    except KeyError:
        raise ValueError(f"[git] week_start must be one of {sorted(WEEK_STARTS)}, not {week_start!r}") from None


def week_bounds(d: date, week_start: str = "monday") -> tuple[date, date]:
    """First and last day of the week containing d (Mon-Sun, or Sun-Sat)."""
    start = d - timedelta(days=(d.weekday() - _start_index(week_start)) % 7)
    return start, start + timedelta(days=6)


def week_branch(d: date, week_start: str = "monday") -> str:
    """Branch name for the week containing d, with years: 2026-12-09 -> '20261207-20261213'.

    Both ends carry the year so weeks that cross New Year stay unambiguous
    (2026-12-30 -> '20261228-20270103'; with Sunday weeks, '20261227-20270102').
    """
    start, end = week_bounds(d, week_start)
    return f"{start:%Y%m%d}-{end:%Y%m%d}"


def trading_week(d: date, week_start: str = "monday") -> tuple[date, date]:
    """Monday and Friday inside the week containing d."""
    start, _ = week_bounds(d, week_start)
    monday = start + timedelta(days=(0 - start.weekday()) % 7)
    return monday, monday + timedelta(days=4)


def weekly_report_path(d: date, week_start: str = "monday") -> str:
    """Weekly summary file for the week containing d: Monday to Friday, full dates."""
    monday, friday = trading_week(d, week_start)
    return f"reports/weekly/{monday.isoformat()}_to_{friday.isoformat()}.md"


def parse_branch(name: str) -> tuple[date, date] | None:
    """'20261207-20261213' -> (2026-12-07, 2026-12-13); anything else -> None."""
    m = _BRANCH.match(name)
    if not m:
        return None
    try:
        start, end = (date(int(s[:4]), int(s[4:6]), int(s[6:])) for s in m.groups())
    except ValueError:
        return None
    return (start, end) if start <= end else None


def prune_cutoff(d: date, week_start: str, keep_weeks: int) -> date:
    """Week branches that start before this date are old: keep this week plus keep_weeks earlier ones."""
    start, _ = week_bounds(d, week_start)
    return start - timedelta(days=7 * keep_weeks)


def old_branches(names: list[str], d: date, week_start: str, keep_weeks: int) -> list[str]:
    """Week branches (YYYYMMDD-YYYYMMDD) older than the kept window, oldest first. keep_weeks <= 0: none."""
    if keep_weeks <= 0:
        return []
    cutoff = prune_cutoff(d, week_start, keep_weeks)
    return sorted({n for n in names if (b := parse_branch(n)) and b[0] < cutoff})
