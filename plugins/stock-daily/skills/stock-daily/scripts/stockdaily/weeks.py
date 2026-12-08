"""Calendar helpers for the ledger's git workflow: one branch per Monday-Sunday week."""

from __future__ import annotations

from datetime import date, timedelta


def week_bounds(d: date) -> tuple[date, date]:
    """Monday and Sunday of the week containing d."""
    monday = d - timedelta(days=d.weekday())
    return monday, monday + timedelta(days=6)


def week_branch(d: date) -> str:
    """Branch name for the week containing d, with years: 2026-12-09 -> '20261207-20261213'.

    Both ends carry the year so weeks that cross New Year stay unambiguous
    (2026-12-30 -> '20261228-20270103').
    """
    monday, sunday = week_bounds(d)
    return f"{monday:%Y%m%d}-{sunday:%Y%m%d}"


def weekly_report_path(d: date) -> str:
    """Weekly summary file for the week containing d: Monday to Friday, full dates."""
    monday, _ = week_bounds(d)
    friday = monday + timedelta(days=4)
    return f"reports/weekly/{monday.isoformat()}_to_{friday.isoformat()}.md"
