"""Explicit admin and RBAC bootstrap. Run as python -m scripts.auth_seed."""

from __future__ import annotations

import argparse
import base64
import binascii
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import Engine, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

ROLE_PERMISSIONS = {
    "admin": (
        "read_users", "write_users", "delete_users", "assign_roles",
        "read_permissions", "write_permissions",
    ),
    "editor": ("read_users", "read_permissions"),
    "viewer": ("read_users", "read_permissions"),
}

_ARGON2ID = re.compile(
    r"\$argon2id\$v=19\$m=([1-9][0-9]{0,5}),t=([1-9][0-9]?),p=([1-9][0-9]?)"
    r"\$([A-Za-z0-9+/]{22,43})\$([A-Za-z0-9+/]{43})"
)
_MAX_HASH_BYTES = 256


class SeedError(Exception):
    """Operator-facing failure that does not include credentials or database values."""


@dataclass(frozen=True)
class SeedResult:
    admin_created: bool
    catalog_rows_added: int


def _decode_phc(value: str) -> bytes:
    decoded = base64.b64decode(value + "=" * (-len(value) % 4), validate=True)
    if base64.b64encode(decoded).decode("ascii").rstrip("=") != value:
        raise ValueError("Noncanonical PHC encoding")
    return decoded


def _valid_hash(value: str) -> bool:
    match = _ARGON2ID.fullmatch(value)
    if not match:
        return False
    memory, passes, parallelism = map(int, match.groups()[:3])
    if not (
        19_456 <= memory <= 262_144 and 2 <= passes <= 10 and 1 <= parallelism <= 8
    ):
        return False
    try:
        salt, digest = map(_decode_phc, match.groups()[3:])
    except (ValueError, binascii.Error):
        return False
    return 16 <= len(salt) <= 32 and len(digest) == 32


def _require_migration(conn: Connection) -> None:
    scripts = ScriptDirectory(str(Path(__file__).resolve().parents[1] / "alembic"))
    heads = scripts.get_heads()
    if (
        len(heads) != 1
        or MigrationContext.configure(conn).get_current_heads() != tuple(heads)
        or not any(
            script.revision == "0002_auth_rbac" and script.down_revision == "0001_baseline"
            for script in scripts.iterate_revisions(heads[0], "base")
        )
    ):
        raise SeedError("The database is not on the canonical auth migration chain at head.")


def seed_admin(
    engine: Engine, *, email: str, username: str, password_hash: str,
    require_migration: bool = True,
) -> SeedResult:
    """Add the baseline catalog and create a new administrator in one transaction."""
    email = email.strip()
    if (
        len(email) > 255
        or not re.fullmatch(r"[^@\s]+@[^@\s]+", email)
        or not username
        or username != username.strip()
        or len(username) > 150
        or any(not char.isprintable() for char in email + username)
    ):
        raise SeedError("Supply a valid admin email and a nonempty, unpadded username.")
    if not _valid_hash(password_hash):
        raise SeedError("Supply an encoded Argon2id v19 hash with the documented parameters.")
    if engine.dialect.name != "postgresql":
        raise SeedError("The auth seed requires PostgreSQL.")

    from app.auth import Permission, Role, RolePermission, User, UserRole

    users, roles, permissions = User.__table__, Role.__table__, Permission.__table__
    user_roles, role_permissions = UserRole.__table__, RolePermission.__table__
    catalog_rows_added = 0
    with engine.begin() as conn:
        if require_migration:
            _require_migration(conn)

        role_ids = {}
        for name in sorted(ROLE_PERMISSIONS):
            new_id = conn.scalar(
                insert(roles).values(name=name)
                .on_conflict_do_nothing(constraint="uq_roles_name")
                .returning(roles.c.id)
            )
            role = conn.execute(
                select(roles.c.id, roles.c.is_active).where(roles.c.name == name).with_for_update()
            ).one()
            if not role.is_active:
                raise SeedError("A baseline role is inactive; review RBAC before retrying.")
            role_ids[name] = role.id
            catalog_rows_added += new_id is not None

        permission_ids = {}
        for name in sorted({key for keys in ROLE_PERMISSIONS.values() for key in keys}):
            new_id = conn.scalar(
                insert(permissions).values(name=name)
                .on_conflict_do_nothing(constraint="uq_permissions_name")
                .returning(permissions.c.id)
            )
            permission = conn.execute(
                select(permissions.c.id, permissions.c.is_active)
                .where(permissions.c.name == name).with_for_update()
            ).one()
            if not permission.is_active:
                raise SeedError("A baseline permission is inactive; review RBAC before retrying.")
            permission_ids[name] = permission.id
            catalog_rows_added += new_id is not None

        for name, keys in ROLE_PERMISSIONS.items():
            role_id = role_ids[name]
            expected_ids = {permission_ids[key] for key in keys}
            current_ids = set(conn.scalars(
                select(role_permissions.c.permission_id).where(role_permissions.c.role_id == role_id)
            ))
            if current_ids - expected_ids:
                raise SeedError("A baseline role has unexpected grants; review RBAC before retrying.")
            if expected_ids - current_ids and conn.scalar(
                select(user_roles.c.id).where(user_roles.c.role_id == role_id).limit(1)
            ) is not None:
                raise SeedError("Adding missing grants would change access for existing role members.")
            for key in keys:
                if permission_ids[key] in current_ids:
                    continue
                new_id = conn.scalar(
                    insert(role_permissions).values(role_id=role_id, permission_id=permission_ids[key])
                    .on_conflict_do_nothing(constraint="uq_role_permissions_role_id_permission_id")
                    .returning(role_permissions.c.id)
                )
                catalog_rows_added += new_id is not None

        user_id = conn.scalar(
            insert(users).values(email=email, username=username, hashed_password=password_hash)
            .on_conflict_do_nothing().returning(users.c.id)
        )
        if user_id is not None:
            conn.execute(insert(user_roles).values(user_id=user_id, role_id=role_ids["admin"]))
            return SeedResult(admin_created=True, catalog_rows_added=catalog_rows_added)

        matches = conn.execute(
            select(
                users.c.id, users.c.is_active, users.c.is_locked, users.c.deleted_at,
                (func.lower(users.c.email) == func.lower(email)).label("email_matches"),
                (users.c.username == username).label("username_matches"),
            ).where(or_(func.lower(users.c.email) == func.lower(email), users.c.username == username))
            .with_for_update()
        ).all()
        if len(matches) == 1:
            account = matches[0]
            if (
                account.email_matches and account.username_matches and account.is_active
                and not account.is_locked and account.deleted_at is None
                and conn.scalar(select(user_roles.c.id).where(
                    user_roles.c.user_id == account.id, user_roles.c.role_id == role_ids["admin"],
                )) is not None
            ):
                return SeedResult(admin_created=False, catalog_rows_added=catalog_rows_added)
        raise SeedError(
            "An existing account conflicts with the requested identity or is not an eligible "
            "administrator. The seed did not modify it."
        )


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        # Never echo invalid arguments: an operator may have pasted a secret.
        self.exit(2, "Invalid arguments. Run with --help for usage.\n")


def main(argv: list[str] | None = None) -> int:
    parser = _ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    parser.add_argument("--username", required=True)
    args = parser.parse_args(argv)
    if not os.environ.get("DATABASE_URL", "").strip():
        print("Set DATABASE_URL explicitly to the intended migrated PostgreSQL database.", file=sys.stderr)
        return 1
    if sys.stdin.isatty():
        print("Pipe an encoded password hash from a secret store; do not type it here.", file=sys.stderr)
        return 1

    engine = None
    try:
        raw = sys.stdin.buffer.readline(_MAX_HASH_BYTES + 2)
        if len(raw) > _MAX_HASH_BYTES + 1 or sys.stdin.buffer.read(1):
            raise SeedError("Expected exactly one encoded password hash on stdin.")
        password_hash = raw.removesuffix(b"\n").decode("ascii")
        from app.db import engine as configured_engine

        engine = configured_engine
        engine.hide_parameters = True
        result = seed_admin(engine, email=args.email, username=args.username, password_hash=password_hash)
    except SeedError as exc:
        print(f"Seed failed: {exc}", file=sys.stderr)
        return 1
    except (CommandError, ImportError, SQLAlchemyError, ValueError, OSError):
        # Driver errors can include SQL parameters, connection details or identities.
        print("Seed failed. Check the database configuration, migration and hash input.", file=sys.stderr)
        return 1
    finally:
        if engine is not None:
            engine.dispose()

    status = "Administrator created" if result.admin_created else "Existing administrator unchanged"
    print(f"{status}. Baseline RBAC rows added: {result.catalog_rows_added}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
