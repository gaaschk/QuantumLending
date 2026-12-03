"""Database configuration, auth migration, and PostgreSQL contract tests.

These run against a real PostgreSQL via the session-scoped ``pg_engine``
fixture (see ``tests/conftest.py``) and skip with a clear message when
``DATABASE_URL`` is unset. The in-memory suite is unaffected either way.

Pure-logic tests (URL rewriting) run everywhere; anything needing the
database builds on ``pg_engine``.
"""

from __future__ import annotations

import os
from unittest import mock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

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


def test_alembic_head_and_tables_after_upgrade(pg_engine):
    with pg_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public'"
            )
        ).scalars().all()
        version = conn.execute(text("SELECT version_num FROM alembic_version"))
        assert version.scalar_one() == "0006_lending_state"
    assert set(rows) == {
        "alembic_version", "users", "roles", "permissions",
        "user_roles", "role_permissions",
        "auth_sessions", "auth_login_throttles",
        "auth_user_invitations", "auth_user_admin_audit", "invitation_smtp_settings", "lending_state",
    }


def test_database_enforces_auth_contract(pg_engine):
    # Direct SQL bypasses ORM validation and relationship cascades.
    with pg_engine.connect() as conn:
        def run(sql, **params):
            return conn.execute(text(sql), params)

        def rejected(constraint, sql, **params):
            with pytest.raises(IntegrityError) as error, conn.begin_nested():
                run(sql, **params)
            assert error.value.orig.diag.constraint_name == constraint

        insert_user = (
            "INSERT INTO users (email, username, hashed_password) "
            "VALUES (:email, :username, 'test-hash') "
            "RETURNING id, created_at, updated_at, is_active, is_locked"
        )
        actor, created, updated, active, locked = run(
            insert_user, email="Actor@example.test", username="actor",
        ).one()
        assert isinstance(actor, UUID)
        assert created.utcoffset() is not None and created == updated
        assert active is True and locked is False
        user = run(insert_user, email="user@example.test", username="user").one().id
        role = run(
            "INSERT INTO roles (name, created_by_id) VALUES ('constraint-test-role', :actor) RETURNING id",
            actor=actor,
        ).scalar_one()
        permission = run(
            "INSERT INTO permissions (name, updated_by_id) VALUES ('read', :actor) RETURNING id",
            actor=actor,
        ).scalar_one()
        run("UPDATE users SET created_by_id = :actor WHERE id = :user", actor=actor, user=user)

        rejected("ck_users_deleted_inactive",
                 "UPDATE users SET deleted_at = now() WHERE id = :actor", actor=actor)
        run("UPDATE users SET deleted_at = now(), is_active = false WHERE id = :actor", actor=actor)
        rejected("ux_users_email_lower", insert_user, email="ACTOR@example.test", username="new")
        rejected("uq_users_username", insert_user, email="other@example.test", username="user")
        rejected("uq_roles_name", "INSERT INTO roles (name) VALUES ('constraint-test-role')")
        rejected("uq_permissions_name", "INSERT INTO permissions (name) VALUES ('read')")

        user_grant = "INSERT INTO user_roles (user_id, role_id) VALUES (:user, :role)"
        role_grant = "INSERT INTO role_permissions (role_id, permission_id) VALUES (:role, :perm)"
        rejected("fk_user_roles_user_id", user_grant, user=uuid4(), role=role)
        rejected("fk_role_permissions_permission_id", role_grant, role=role, perm=uuid4())
        run(user_grant, user=user, role=role)
        run(role_grant, role=role, perm=permission)
        rejected("uq_user_roles_user_id_role_id", user_grant, user=user, role=role)
        rejected("uq_role_permissions_role_id_permission_id", role_grant, role=role, perm=permission)

        run("DELETE FROM users WHERE id = :actor", actor=actor)
        assert run("SELECT created_by_id FROM users WHERE id = :user", user=user).scalar_one() is None
        assert run("SELECT created_by_id FROM roles WHERE id = :role", role=role).scalar_one() is None
        assert run(
            "SELECT updated_by_id FROM permissions WHERE id = :perm", perm=permission
        ).scalar_one() is None
        run("DELETE FROM users WHERE id = :user", user=user)
        assert not run("SELECT 1 FROM user_roles WHERE user_id = :user", user=user).first()
        # Deleting the role removes grants without removing their endpoints.
        other = run(insert_user, email="other@example.test", username="other").one().id
        run(user_grant, user=other, role=role)
        run("DELETE FROM roles WHERE id = :role", role=role)
        assert not run("SELECT 1 FROM user_roles WHERE role_id = :role", role=role).first()
        assert not run("SELECT 1 FROM role_permissions WHERE role_id = :role", role=role).first()
        assert run("SELECT id FROM users WHERE id = :user", user=other).scalar_one() == other
        assert run(
            "SELECT id FROM permissions WHERE id = :perm", perm=permission,
        ).scalar_one() == permission
        role = run("INSERT INTO roles (name) VALUES ('other') RETURNING id").scalar_one()
        run(role_grant, role=role, perm=permission)
        run("DELETE FROM permissions WHERE id = :perm", perm=permission)
        assert not run(
            "SELECT 1 FROM role_permissions WHERE permission_id = :perm", perm=permission,
        ).first()
        assert run("SELECT id FROM roles WHERE id = :role", role=role).scalar_one() == role


def test_health_reports_db_ok_with_live_postgres(pg_engine):
    from fastapi.testclient import TestClient

    from app.db import check_db

    assert check_db() is True
    from app.main import app

    client = TestClient(app)
    body = client.get("/api/v1/health").json()
    assert body["status"] == "ok"
    assert body["db"] == "ok"
    assert body["lending_storage"] == "postgresql"


def test_sessions_roundtrip(pg_engine):
    from app.auth.models import Permission, Role, User
    from app.db import SessionLocal

    with SessionLocal() as session:
        user = User(email=" Session@example.test ", username="session", hashed_password="test-hash")
        role = Role(name="session-reader")
        role.permissions.append(Permission(name="session-read"))
        user.roles.append(role)
        session.add(user)
        session.flush()
        user_id = user.id
        session.expunge_all()
        reloaded = session.get(User, user_id)
        assert reloaded.email == "Session@example.test"
        assert [permission.name for permission in reloaded.roles[0].permissions] == ["session-read"]
