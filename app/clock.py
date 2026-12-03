"""Injectable deterministic clock.

Tests and the CLI demo substitute a fixed date so the whole flow (amortization
schedules, delinquency buckets, statements) is reproducible. Services must
call :func:`today` rather than ``datetime.date.today()``.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, timedelta

_current: date | None = None
_scope: ContextVar[date | None] = ContextVar('lending_date', default=None)


@contextmanager
def scoped(day: date):
    token = _scope.set(day)
    try:
        yield
    finally:
        _scope.reset(token)


def today() -> date:
    if (pinned := _scope.get()) is not None:
        return pinned
    if _current is not None:
        return _current
    return date.today()


def set_today(d: date | None) -> None:
    """Pin (or, with None, unpin) the clock used by :func:`today`."""
    global _current
    _current = d


def advance(days: int) -> None:
    """Advance the pinned clock (no-op when the clock is unpinned)."""
    if (pinned := _scope.get()) is not None:
        _scope.set(pinned + timedelta(days=days))
    elif _current is not None:
        set_today(_current + timedelta(days=days))
