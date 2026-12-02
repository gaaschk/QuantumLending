"""PostgreSQL configuration and sessions for auth and RBAC.

Everything database-related is configured from the ``DATABASE_URL``
environment variable; no credentials are hardcoded anywhere. The local
development default assumes a trust-authenticated PostgreSQL on
localhost:5432 (e.g. Postgres.app on macOS):

    postgresql+psycopg://localhost:5432/quantumlending

Auth models register on ``Base`` when imported. LOS domain models stay in
the in-memory ``StoreIndex``.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import Pool

# Local dev default: no credentials, TCP to localhost (a Postgres.app-style
# install trusts the local OS user). Override with DATABASE_URL.
DEFAULT_DATABASE_URL = "postgresql+psycopg://localhost:5432/quantumlending"

# Cap on how long a health-check connection may take to establish, so a
# hung database cannot hang /api/v1/health.
_CONNECT_TIMEOUT_SECONDS = 3


class Base(DeclarativeBase):
    """Shared declarative base for database-backed models."""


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


def make_engine(url: str | None = None, *, poolclass: type[Pool] | None = None) -> Engine:
    """Build an engine for *url* (default: the effective database URL).

    ``pool_pre_ping`` drops connections the server has closed underneath us.
    """
    return create_engine(
        _ensure_psycopg_driver(url) if url else database_url(),
        poolclass=poolclass,
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"connect_timeout": _CONNECT_TIMEOUT_SECONDS},
    )


engine: Engine = make_engine()
"""Process-wide engine for the configured database.

Creating an ``Engine`` opens no connection; the first ``connect()`` does.
"""

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


def get_db() -> Iterator[Session]:
    """Yield a SQLAlchemy session; callers decide when to commit."""
    with SessionLocal() as db:
        yield db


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
