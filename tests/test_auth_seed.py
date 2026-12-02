"""Seed contract tests. PostgreSQL cases use isolated schemas in the test DB."""

from __future__ import annotations

import base64
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from app.db import Base
from scripts.auth_seed import SeedError, seed_admin

ROOT = Path(__file__).resolve().parents[1]
ADMIN = {"email": "Admin@example.test", "username": "bootstrap-admin"}
TABLES = ("users", "roles", "permissions", "user_roles", "role_permissions")
READS = {"read_users", "read_permissions"}
EXPECTED = {
    "admin": READS | {"write_users", "delete_users", "assign_roles", "write_permissions"},
    "editor": READS,
    "viewer": READS,
}


@pytest.fixture
def encoded_hash():
    def new_hash():
        # Synthetic digest to test storage/format without adding a login hasher.
        salt, digest = [
            base64.b64encode(os.urandom(size)).decode().rstrip("=") for size in (16, 32)
        ]
        return f"$argon2id$v=19$m=19456,t=2,p=1${salt}${digest}"

    return new_hash


@pytest.fixture
def seed_engine(pg_engine):
    schema = "seed_" + uuid4().hex
    with pg_engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    url = pg_engine.url.update_query_dict({"options": f"-csearch_path={schema}"})
    engine = create_engine(url)
    try:
        yield engine
    finally:
        engine.dispose()
        with pg_engine.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))


@pytest.fixture
def metadata_engine(seed_engine):
    from app.auth import Permission, Role, RolePermission, User, UserRole

    Base.metadata.create_all(seed_engine, tables=[
        model.__table__ for model in (User, Role, Permission, RolePermission, UserRole)
    ])
    return seed_engine


def _snapshot(engine):
    with engine.connect() as conn:
        return {
            table: conn.execute(text(f"SELECT * FROM {table} ORDER BY id")).all()
            for table in TABLES
        }


def _assert_catalog(engine, password_hash):
    with engine.connect() as conn:
        assert set(conn.scalars(text("SELECT name FROM roles"))) == set(EXPECTED)
        assert set(conn.scalars(text("SELECT name FROM permissions"))) == set.union(*EXPECTED.values())
        assert set(conn.execute(text("""
            SELECT r.name, p.name FROM role_permissions rp
            JOIN roles r ON r.id = rp.role_id JOIN permissions p ON p.id = rp.permission_id
        """))) == {(role, key) for role, keys in EXPECTED.items() for key in keys}
        assert conn.execute(text("""
            SELECT u.email, u.username, u.hashed_password, u.is_active, u.is_locked,
                   u.deleted_at, r.name
            FROM users u JOIN user_roles ur ON ur.user_id = u.id JOIN roles r ON r.id = ur.role_id
        """)).all() == [(ADMIN["email"], ADMIN["username"], password_hash, True, False, None, "admin")]
    assert len(_snapshot(engine)["users"]) == 1


def _seed_metadata(engine, password_hash, **identity):
    return seed_admin(engine, password_hash=password_hash, require_migration=False, **(identity or ADMIN))


def _cli(db_url, secret, *args):
    env = dict(os.environ)
    if db_url is None:
        env.pop("DATABASE_URL", None)
    else:
        env["DATABASE_URL"] = db_url
    return subprocess.run(
        [sys.executable, "-m", "scripts.auth_seed", "--email", ADMIN["email"],
         "--username", ADMIN["username"], *args],
        cwd=ROOT, env=env, input=secret, text=True, capture_output=True, timeout=15,
    )


def test_exact_seed_and_case_insensitive_retry_preserves_every_row(metadata_engine, encoded_hash):
    password_hash = encoded_hash()
    first = _seed_metadata(metadata_engine, password_hash)
    assert (first.admin_created, first.catalog_rows_added) == (True, 19)
    _assert_catalog(metadata_engine, password_hash)
    before = _snapshot(metadata_engine)
    retry = _seed_metadata(
        metadata_engine, encoded_hash(), email="  admin@EXAMPLE.test  ", username=ADMIN["username"],
    )
    assert (retry.admin_created, retry.catalog_rows_added) == (False, 0)
    assert _snapshot(metadata_engine) == before


def test_concurrent_retries_create_once(metadata_engine, encoded_hash):
    barrier = Barrier(4)

    def bootstrap():
        password_hash = encoded_hash()
        barrier.wait(timeout=10)
        return _seed_metadata(metadata_engine, password_hash), password_hash

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: bootstrap(), range(4)))

    assert sorted((r.admin_created, r.catalog_rows_added) for r, _ in results) == [
        (False, 0), (False, 0), (False, 0), (True, 19),
    ]
    _assert_catalog(metadata_engine, next(value for r, value in results if r.admin_created))


@pytest.mark.parametrize("email,username", [
    ("Admin@example.test", "bootstrap-admin"),  # exact identity, not an administrator
    ("admin@EXAMPLE.test", "other-user"),  # email-only collision
    ("other@example.test", "bootstrap-admin"),  # username-only collision
])
def test_existing_user_collision_never_promotes_and_rolls_back_catalog(
    metadata_engine, encoded_hash, email, username,
):
    with metadata_engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO users (email, username, hashed_password) VALUES (:email, :username, :hash)
        """), {"email": email, "username": username, "hash": encoded_hash()})
    before = _snapshot(metadata_engine)
    with pytest.raises(SeedError, match="existing account conflicts"):
        _seed_metadata(metadata_engine, encoded_hash())
    assert _snapshot(metadata_engine) == before


@pytest.mark.parametrize("mutation", ["inactive", "locked", "deleted", "revoked"])
def test_unsafe_existing_admin_is_not_repaired(metadata_engine, encoded_hash, mutation):
    _seed_metadata(metadata_engine, encoded_hash())
    statements = {
        "inactive": "UPDATE users SET is_active = false",
        "locked": "UPDATE users SET is_locked = true",
        "deleted": "UPDATE users SET is_active = false, deleted_at = :now",
        "revoked": "DELETE FROM user_roles",
    }
    with metadata_engine.begin() as conn:
        conn.execute(text(statements[mutation]), {"now": datetime.now(timezone.utc)})
    before = _snapshot(metadata_engine)
    with pytest.raises(SeedError, match="not an eligible"):
        _seed_metadata(metadata_engine, encoded_hash())
    assert _snapshot(metadata_engine) == before


@pytest.mark.parametrize("statement,message", [
    ("UPDATE roles SET is_active = false WHERE name = 'viewer'", "role is inactive"),
    ("UPDATE permissions SET is_active = false WHERE name = 'read_users'", "permission is inactive"),
    ("""INSERT INTO role_permissions (role_id, permission_id)
        SELECT r.id, p.id FROM roles r, permissions p
        WHERE r.name = 'editor' AND p.name = 'write_users'""", "unexpected grants"),
    ("""DELETE FROM role_permissions
        WHERE role_id = (SELECT id FROM roles WHERE name = 'admin')""", "existing role members"),
])
def test_rbac_drift_is_not_silently_reconciled(metadata_engine, encoded_hash, statement, message):
    _seed_metadata(metadata_engine, encoded_hash())
    with metadata_engine.begin() as conn:
        conn.execute(text(statement))
    before = _snapshot(metadata_engine)
    with pytest.raises(SeedError, match=message):
        _seed_metadata(metadata_engine, encoded_hash())
    assert _snapshot(metadata_engine) == before


def test_seed_preserves_custom_rows_and_can_fill_unoccupied_roles(metadata_engine, encoded_hash):
    with metadata_engine.begin() as conn:
        conn.execute(text("INSERT INTO roles (name) VALUES ('external'), ('viewer')"))
        conn.execute(text("INSERT INTO permissions (name) VALUES ('external_permission')"))
        conn.execute(text("""
            INSERT INTO role_permissions (role_id, permission_id)
            SELECT r.id, p.id FROM roles r, permissions p
            WHERE r.name = 'external' AND p.name = 'external_permission'
        """))
    before = _snapshot(metadata_engine)
    result = _seed_metadata(metadata_engine, encoded_hash())
    assert (result.admin_created, result.catalog_rows_added) == (True, 18)
    after = _snapshot(metadata_engine)
    assert all(set(rows) <= set(after[table]) for table, rows in before.items())
    with metadata_engine.connect() as conn:
        assert set(conn.scalars(text("""
            SELECT p.name FROM role_permissions rp JOIN permissions p ON p.id = rp.permission_id
            JOIN roles r ON r.id = rp.role_id WHERE r.name = 'viewer'
        """))) == READS


def test_cli_does_not_fall_back_to_default_database(encoded_hash):
    result = _cli(None, encoded_hash())
    assert result.returncode == 1
    assert "Set DATABASE_URL explicitly" in result.stderr


@pytest.mark.parametrize("kind", ["plaintext", "wrong_algorithm", "weak", "bad_encoding", "multiline"])
def test_cli_rejects_malformed_secret_without_echo(encoded_hash, kind):
    valid = encoded_hash()
    secret = {
        "plaintext": "not-a-password-hash",
        "wrong_algorithm": valid.replace("argon2id", "argon2i"),
        "weak": valid.replace("m=19456", "m=1024"),
        "bad_encoding": valid[:-1] + "B",
        "multiline": valid + "\nextra-line",
    }[kind]
    result = _cli("postgresql+psycopg://localhost:1/not-contacted", secret)
    assert result.returncode == 1
    assert secret not in result.stdout + result.stderr
    assert valid not in result.stdout + result.stderr
    assert "Argon2id" in result.stderr or "exactly one" in result.stderr


@pytest.mark.parametrize("legacy_revision", [None, "0002_auth"])
def test_cli_rejects_unversioned_or_divergent_schema(metadata_engine, encoded_hash, legacy_revision):
    if legacy_revision:
        with metadata_engine.begin() as conn:
            conn.execute(text("CREATE TABLE alembic_version (version_num varchar(32) NOT NULL)"))
            conn.execute(text("INSERT INTO alembic_version VALUES (:revision)"),
                         {"revision": legacy_revision})
    before = _snapshot(metadata_engine)
    password_hash = encoded_hash()
    result = _cli(metadata_engine.url.render_as_string(hide_password=False), password_hash)
    assert result.returncode == 1
    assert "not on the canonical auth migration chain" in result.stderr
    assert password_hash not in result.stdout + result.stderr
    assert _snapshot(metadata_engine) == before


def test_cli_seeds_only_after_canonical_alembic_upgrade(seed_engine, encoded_hash):
    if not (ROOT / "alembic/versions/0002_auth_rbac.py").is_file():
        pytest.skip("TASK-3 canonical auth migration is not integrated")
    url = seed_engine.url.render_as_string(hide_password=False)
    password_hash = encoded_hash()
    upgrade = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT, env={**os.environ, "DATABASE_URL": url}, capture_output=True, timeout=15,
    )
    assert upgrade.returncode == 0, "Alembic upgrade did not complete"
    result = _cli(url, password_hash + "\n")
    assert result.returncode == 0
    assert "Administrator created. Baseline RBAC rows added: 19." in result.stdout
    assert password_hash not in result.stdout + result.stderr
    _assert_catalog(seed_engine, password_hash)
    result = _cli(url, encoded_hash())
    assert result.returncode == 0
    assert "Existing administrator unchanged. Baseline RBAC rows added: 0." in result.stdout
    _assert_catalog(seed_engine, password_hash)
