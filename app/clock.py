"""Injectable deterministic clock.

Tests and the CLI demo substitute a fixed date so the whole flow (amortization
schedules, delinquency buckets, statements) is reproducible. Services must
call :func:`today` rather than ``datetime.date.today()``.
"""

from __future__ import annotations

from datetime import date, timedelta

_current: date | None = None


def today() -> date:
    if _current is not None:
        return _current
    return date.today()


def set_today(d: date | None) -> None:
    """Pin (or, with None, unpin) the clock used by :func:`today`."""
    global _current
    _current = d


def advance(days: int) -> None:
    """Advance the pinned clock (no-op when the clock is unpinned)."""
    if _current is not None:
        set_today(_current + timedelta(days=days))
