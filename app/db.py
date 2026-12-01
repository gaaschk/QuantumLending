"""PostgreSQL persistence foundation (Phase 1).

Everything database-related is configured from the ``DATABASE_URL``
environment variable; no credentials are hardcoded anywhere. The local
development default assumes a trust-authenticated PostgreSQL on
localhost:5432 (e.g. Postgres.app on macOS):

    postgresql+psycopg://localhost:5432/quantumlending

Phase 1 scope: engine, session factory, FastAPI dependency, health probe,
and the (empty) declarative ``Base`` that Alembic is wired to. Domain
models stay in the in-memory ``StoreIndex`` for now; Phase 2 moves them
onto SQLAlchemy tables registered on ``Base``.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

# Local dev default: no credentials, TCP to localhost (a Postgres.app-style
# install trusts the local OS user). Override with DATABASE_URL.
DEFAULT_DATABASE_URL = "postgresql+psycopg://localhost:5432/quantumlending"

# Cap on how long a health-check connection may take to establish, so a
# hung database cannot hang /api/v1/health.
_CONNECT_TIMEOUT_SECONDS = 3


class Base(DeclarativeBase):
    """Declarative base for Phase 2 domain tables (intentionally empty now)."""


def database_url() -> str:
    """Effective database URL: ``$DATABASE_URL``, else the local dev default."""
    raw = os.environ.get("DATABASE_URL", "").strip()
    return _ensure_psycopg_driver(raw) if raw else DEFAULT_DATABASE_URL


def _ensure_psycopg_driver(raw: str) -> str:
    """Upgrade bare postgresql:// / postgres:// URLs to the psycopg v3 driver.

    ``postgresql://`` and ``postgres://`` are the most common URL spellings
    in the wild; with SQLAlchemy they would silently pick psycopg2 (not
    installed), so rewrite them to the bundled psycopg v3 dialect.
    """
    for prefix in ("postgresql://", "postgres://"):
        if raw.startswith(prefix):
            return "postgresql+psycopg://" + raw[len(prefix):]
    return raw


def make_engine(url: str | None = None) -> Engine:
    """Build an engine for *url* (default: the effective database URL).

    ``pool_pre_ping`` drops connections the server has closed underneath us.
    """
    return create_engine(
        url or database_url(),
        pool_pre_ping=True,
        connect_args={"connect_timeout": _CONNECT_TIMEOUT_SECONDS},
    )


engine: Engine = make_engine()
"""Process-wide engine for the configured database.

Creating an ``Engine`` opens no connection; the first ``connect()`` does.
"""

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a SQLAlchemy session.

    Deliberately unused by routes for now (the store is still in memory);
    Phase 2 adopts it where persistence lands.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_db(target: Engine | None = None) -> bool:
    """True when ``SELECT 1`` succeeds against the engine.

    Never raises: callers (health) must stay up when the database is down.
    """
    try:
        with (target or engine).connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
