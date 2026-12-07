"""stockdaily: deterministic calculations behind the stock-daily skill.

Every number the skill reports (buy ranges, cash ratio, concentration,
wash-sale windows, account cost reconciliation) is computed here, so the
analysis is reproducible and testable instead of being done "in the head"
of the model.

Standard library only (Python 3.11+, uses tomllib).
"""

__version__ = "0.1.0"
