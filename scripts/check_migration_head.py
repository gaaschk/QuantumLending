"""Fail unless the release has one auth-aware head and PostgreSQL is at it."""

from __future__ import annotations

import argparse
import os

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import inspect
from sqlalchemy.exc import SQLAlchemyError

BASELINE = "0001_baseline"
AUTH = "0002_auth_rbac"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--graph-only", action="store_true")
    mode.add_argument("--before-upgrade", action="store_true")
    mode.add_argument("--expected-current", choices=[BASELINE])
    args = parser.parse_args()

    script = ScriptDirectory.from_config(Config("alembic.ini"))
    heads = script.get_heads()
    if len(heads) != 1 or script.get_bases() != [BASELINE]:
        raise SystemExit(f"Expected one head rooted at {BASELINE}; found {heads}")
    try:
        auth = script.get_revision(AUTH)
    except CommandError:
        raise SystemExit(f"Release is missing {AUTH}") from None
    if auth is None or auth.revision != AUTH or auth.down_revision != BASELINE:
        raise SystemExit(f"Expected {AUTH} immediately after {BASELINE}")

    if args.graph_only:
        print(f"Release migration head: {heads[0]}")
        return

    if not os.environ.get("DATABASE_URL", "").strip():
        raise SystemExit("An explicit DATABASE_URL is required")

    try:
        from app.db import make_engine

        engine = make_engine()
    except (SQLAlchemyError, ValueError):
        raise SystemExit("Invalid PostgreSQL database configuration") from None

    try:
        if engine.dialect.name != "postgresql":
            raise SystemExit("Expected a PostgreSQL DATABASE_URL")
        with engine.connect() as connection:
            current = MigrationContext.configure(connection).get_current_heads()
            if args.before_upgrade and not current:
                tables = set(inspect(connection).get_table_names()) - {"alembic_version"}
                if tables:
                    raise SystemExit("Refusing to migrate a nonempty unversioned database")
    finally:
        engine.dispose()

    if args.before_upgrade:
        lineage = {revision.revision for revision in script.walk_revisions()}
        if len(current) > 1 or (current and current[0] not in lineage):
            raise SystemExit(f"Refusing to migrate unexpected database revisions: {current}")
        print(f"Verified upgrade input: {current[0] if current else 'empty database'}")
    else:
        expected = args.expected_current or heads[0]
        if current != (expected,):
            raise SystemExit(f"Expected database revision {expected}; found {current}")
        print(f"Verified database revision: {expected}")


if __name__ == "__main__":
    main()
