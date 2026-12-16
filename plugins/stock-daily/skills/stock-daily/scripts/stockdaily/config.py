"""Locate the private ledger directory and load its TOML config files."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ENV_VAR = "STOCK_LEDGER_DIR"

DEFAULT_RULES: dict[str, Any] = {
    "cash": {"min_cash_ratio": 0.10, "cash_like_symbols": [], "floor_counts_cash_like": False},
    "concentration": {"max_single": 0.15, "groups": []},
    "buy_range": {
        "upper_sma50_mult": 1.03,
        "upper_target_mult": 0.85,
        "lower_sma200_mult": 0.97,
        "downtrend_sma50_vs_sma200": 0.98,
        "downtrend_lower_sma50_mult": 0.93,
    },
    "wash_sale": {"window_days": 30},
    "movers": {"threshold_pct": 3.0},
    "profit": {"count_interest": False},
}


@dataclass
class Account:
    id: str
    label: str = ""
    last4: str = ""
    role: str = ""
    default: bool = False
    margin_buffer: float = 0.0
    notes: str = ""


@dataclass
class Config:
    root: Path
    profile: dict[str, Any] = field(default_factory=dict)
    rules: dict[str, Any] = field(default_factory=dict)
    accounts: list[Account] = field(default_factory=list)

    @property
    def ledger_dir(self) -> Path:
        return self.root / "ledger"

    @property
    def cache_dir(self) -> Path:
        return self.root / "cache"

    def account(self, account_id: str) -> Account:
        for acct in self.accounts:
            if acct.id == account_id:
                return acct
        raise KeyError(f"unknown account id: {account_id!r}")

    def symbols(self) -> list[str]:
        """Holdings-independent symbol list: core + watchlist + benchmark, de-duplicated."""
        seen: list[str] = []
        for sym in (
            list(self.profile.get("core_symbols", []))
            + list(self.profile.get("watchlist", []))
            + [self.profile.get("benchmark", "")]
        ):
            if sym and sym not in seen:
                seen.append(sym)
        return seen


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _load_toml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("rb") as fh:
        return tomllib.load(fh)


def resolve_root(explicit: str | os.PathLike[str] | None = None) -> Path:
    """Ledger root: --ledger flag > $STOCK_LEDGER_DIR > current directory."""
    candidate = explicit or os.environ.get(ENV_VAR) or os.getcwd()
    return Path(candidate).expanduser().resolve()


def load_config(root: str | os.PathLike[str] | None = None) -> Config:
    base = resolve_root(root)
    cfg_dir = base / "config"
    profile = _load_toml(cfg_dir / "profile.toml")
    rules = _deep_merge(DEFAULT_RULES, _load_toml(cfg_dir / "rules.toml"))
    raw_accounts = _load_toml(cfg_dir / "accounts.toml").get("accounts", [])
    accounts = [Account(**a) for a in raw_accounts]
    return Config(root=base, profile=profile, rules=rules, accounts=accounts)
