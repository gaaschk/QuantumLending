"""Transactional PostgreSQL storage for the synthetic lending portfolio."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date
import json

from sqlalchemy import CheckConstraint, Date, Integer, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Session, mapped_column

from app import clock
from app.audit import AuditEntry
from app.db import Base
from app.json import dumps
from app.models import StoreIndex
from app.runtime import Runtime


class LendingState(Base):
    __tablename__ = "lending_state"
    __table_args__ = (CheckConstraint("id = 1", name="ck_lending_state_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    demo_date: Mapped[date | None] = mapped_column(Date)
    portfolio: Mapped[dict] = mapped_column(JSONB)
    audit: Mapped[list] = mapped_column(JSONB)


@contextmanager
def portfolio_runtime(db: Session, *, write: bool = False) -> Iterator[Runtime]:
    """Load one aggregate per request; serialize writers before reading state."""
    query = select(LendingState).where(LendingState.id == 1)
    state = db.scalars(query.with_for_update() if write else query).one()
    store = StoreIndex.model_validate(state.portfolio)
    rt = Runtime.build(store=store, transactional=True)
    for entry in state.audit:
        rt.audit_log.restore(AuditEntry(**{**entry, "ts": date.fromisoformat(entry["ts"])}))

    # Commit before the route returns its successful response. Failure leaves
    # the previously committed aggregate untouched, including the clock/audit.
    try:
        with clock.scoped(state.demo_date or date.today()):
            yield rt
            if write:
                state.portfolio = store.model_dump(mode="json")
                state.audit = json.loads(dumps([asdict(entry) for entry in rt.audit_log.entries]))
                state.demo_date = clock.today()
                db.commit()
    except BaseException:
        db.rollback()
        raise
