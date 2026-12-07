"""Calendar helpers for the ledger's git workflow: one branch per Monday-Sunday week."""

from __future__ import annotations

from datetime import date, timedelta


def week_bounds(d: date) -> tuple[date, date]:
    """Monday and Sunday of the week containing d."""
    monday = d - timedelta(days=d.weekday())
    return monday, monday + timedelta(days=6)


def week_branch(d: date) -> str:
    """Branch name for the week containing d, e.g. 2026-12-09 -> '1207-1213'."""
    monday, sunday = week_bounds(d)
    return f"{monday:%m%d}-{sunday:%m%d}"
