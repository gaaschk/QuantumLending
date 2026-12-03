"""Pytest fixtures shared across the suite.

The in-memory LOS tests are unaffected. Database tests run against a real
PostgreSQL *test* database:

* URL: ``LOS_TEST_DATABASE_URL`` if set, else ``DATABASE_URL`` with the
  database name replaced by ``quantumlending_test``. The test URL is put into
  ``DATABASE_URL`` before ``app`` is imported, so the app's engine never
  touches the dev database during tests.
* The public schema is dropped and recreated (then migrated to head) once
  per session, and dropped again at the end.
* With no ``DATABASE_URL`` set, database tests skip with a clear message.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
TEST_DB_NAME = "quantumlending_test"


def _test_database_url() -> str | None:
    explicit = os.environ.get("LOS_TEST_DATABASE_URL", "").strip()
    if explicit:
        return explicit
    base = os.environ.get("DATABASE_URL", "").strip()
    if not base:
        return None
    from sqlalchemy.engine import make_url

    return make_url(base).set(database=TEST_DB_NAME).render_as_string(
        hide_password=False
    )


_TEST_DB_URL = _test_database_url()
if _TEST_DB_URL:
    # Must happen before app.db is imported anywhere.
    os.environ["DATABASE_URL"] = _TEST_DB_URL

SKIP_REASON = (
    "DATABASE_URL not set; skipping PostgreSQL tests. Set it, e.g. "
    "DATABASE_URL=postgresql+psycopg://localhost:5432/quantumlending "
    "(tests use the quantumlending_test database)."
)


def _reset_schema(engine) -> None:
    from sqlalchemy import text

    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))


@pytest.fixture(scope="session")
def pg_engine():
    """Engine on the migrated test database (fresh schema per session)."""
    if not _TEST_DB_URL:
        pytest.skip(SKIP_REASON)

    from alembic import command
    from alembic.config import Config

    from app.db import check_db, engine

    if not check_db(engine):
        pytest.fail(f"DATABASE_URL is set but PostgreSQL is unreachable: {engine.url!r}")

    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    _reset_schema(engine)
    command.upgrade(cfg, "head")
    try:
        yield engine
    finally:
        engine.dispose()
        _reset_schema(engine)
        engine.dispose()


def _authorize_fixture_lending(monkeypatch):
    from uuid import UUID

    from fastapi.testclient import TestClient

    from app.auth.dependencies import CurrentIdentity, get_current_identity, guard_private_api
    from app.main import app

    admin = CurrentIdentity(
        id=UUID(int=1), email="fixture@example.test", username="fixture",
        roles=["admin"], permissions=[], csrf_token="unused",
    )
    monkeypatch.setitem(app.dependency_overrides, guard_private_api, lambda: None)
    monkeypatch.setitem(app.dependency_overrides, get_current_identity, lambda: admin)
    return TestClient(app)


@pytest.fixture
def lending_client(monkeypatch, tmp_path):
    """Test the HTTP contract without a database using an explicit test adapter."""
    from contextlib import contextmanager

    from app import main
    from app.runtime import Runtime

    runtime = Runtime.build(data_dir=tmp_path)

    @contextmanager
    def memory_runtime(_, *, write=False):
        yield runtime

    monkeypatch.setattr(main, "portfolio_runtime", memory_runtime)
    return _authorize_fixture_lending(monkeypatch)


@pytest.fixture
def postgres_lending_client(pg_engine, monkeypatch):
    from sqlalchemy import update

    from app.lending_storage import LendingState

    with pg_engine.begin() as conn:
        conn.execute(update(LendingState).values(portfolio={}, audit=[], demo_date=None))
    return _authorize_fixture_lending(monkeypatch)
