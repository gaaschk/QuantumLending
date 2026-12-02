"""Phase 1 persistence-foundation tests.

These run against a real PostgreSQL via the session-scoped ``pg_engine``
fixture (see ``tests/conftest.py``) and skip with a clear message when
``DATABASE_URL`` is unset. The in-memory suite is unaffected either way.

Pure-logic tests (URL rewriting) run everywhere; anything needing the
database builds on ``pg_engine``.
"""

from __future__ import annotations

import os
from unittest import mock

import pytest
from sqlalchemy import text

from app.db import DEFAULT_DATABASE_URL, _ensure_psycopg_driver, database_url


# ---------------------------------------------------------------------------
# URL configuration (no database required)
# ---------------------------------------------------------------------------


def test_default_database_url_is_local_and_credential_free():
    assert DEFAULT_DATABASE_URL == (
        "postgresql+psycopg://localhost:5432/quantumlending"
    )
    assert "@" not in DEFAULT_DATABASE_URL  # no credentials


def test_bare_postgresql_urls_are_upgraded_to_psycopg_v3():
    assert (
        _ensure_psycopg_driver("postgresql://localhost:5432/quantumlending")
        == "postgresql+psycopg://localhost:5432/quantumlending"
    )
    assert (
        _ensure_psycopg_driver("postgres://u:p@db.example.com:6543/los")
        == "postgresql+psycopg://u:p@db.example.com:6543/los"
    )
    # Already-explicit dialects and non-postgres URLs pass through untouched.
    assert (
        _ensure_psycopg_driver("postgresql+psycopg://localhost/q")
        == "postgresql+psycopg://localhost/q"
    )
    assert _ensure_psycopg_driver("sqlite:///./local.db") == "sqlite:///./local.db"


def test_database_url_reads_env_with_local_default():
    with mock.patch.dict(os.environ, {}, clear=True):
        assert database_url() == DEFAULT_DATABASE_URL
    with mock.patch.dict(
        os.environ, {"DATABASE_URL": "postgresql://db.internal:5433/los"}
    ):
        assert database_url() == "postgresql+psycopg://db.internal:5433/los"


# ---------------------------------------------------------------------------
# Health endpoint reports database status without failing
# ---------------------------------------------------------------------------


def test_health_reports_db_error_when_database_is_down():
    from fastapi.testclient import TestClient

    import app.db as db_module
    from app.main import app

    dead = db_module.make_engine("postgresql+psycopg://localhost:59999/nope")
    with mock.patch.object(db_module, "engine", dead):
        r = TestClient(app).get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["db"] == "error"


# ---------------------------------------------------------------------------
# Migration pipeline against the real test database
# ---------------------------------------------------------------------------


def test_alembic_version_table_present_after_upgrade(pg_engine):
    with pg_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public'"
            )
        ).scalars().all()
        version = conn.execute(text("SELECT version_num FROM alembic_version"))
        assert version.scalar() == "0001_baseline"
    assert rows == ["alembic_version"], (
        "Phase 1 must not create domain tables; found: %r" % rows
    )


def test_health_reports_db_ok_with_live_postgres(pg_engine):
    from fastapi.testclient import TestClient

    from app.db import check_db

    assert check_db() is True
    from app.main import app

    client = TestClient(app)
    body = client.get("/api/v1/health").json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"


def test_sessions_roundtrip(pg_engine):
    from app.db import SessionLocal

    with SessionLocal() as session:
        value = session.execute(text("SELECT 42")).scalar()
    assert value == 42
