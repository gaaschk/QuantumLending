"""Shared domain types and primitives for the LOS prototype.

Every service keeps its money in ``Decimal``; all API serialization converts
to string to avoid float precision loss. Dates are always ``date`` values
(the injectable clock in :mod:`app.clock` is the single source of "today").
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date

# --------------------------------------------------------------------------
# Money / rate helpers
# --------------------------------------------------------------------------


def denom(value: int | str | Decimal) -> Decimal:
    """Return *value* as a Decimal, defaulting to 0 when given None."""
    if value is None:
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def money_str(value: Decimal) -> str:
    """Serialize a money amount as a string with 2 decimal places."""
    return str(denom(value).quantize(Decimal("0.01")))


# --------------------------------------------------------------------------
# Synthetic borrower identity
# --------------------------------------------------------------------------


@dataclass
class Borrower:
    """Synthetic borrower. Names and identifiers are fabricated demo data."""

    id: str = field(default_factory=lambda: new_id("brw"))
    first_name: str = "Alex"
    last_name: str = "Sample"
    email: str = "alex.sample@example.com"
    dob: date = field(default_factory=lambda: date(2004, 6, 15))
    credit_score: int = 730  # deterministic starting point for synthetic scoring
    annual_income: Decimal = Decimal("45000")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"
