"""Check the canonical auth migration chain and PostgreSQL's current revision."""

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
SESSIONS = "0003_auth_sessions"
ADMIN = "0004_auth_admin"
SMTP = "0005_invitation_smtp"
HEAD = "0006_lending_state"
LINEAGE = (BASELINE, AUTH, SESSIONS, ADMIN, SMTP, HEAD)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--graph-only", action="store_true")
    mode.add_argument("--before-upgrade", action="store_true")
    mode.add_argument("--expected-current", choices=LINEAGE)
    args = parser.parse_args()

    script = ScriptDirectory.from_config(Config("alembic.ini"))
    heads = script.get_heads()
    if heads != [HEAD] or script.get_bases() != [BASELINE]:
        raise SystemExit(f"Expected one head {HEAD} rooted at {BASELINE}; found {heads}")
    try:
        chain = tuple((revision.revision, revision.down_revision) for revision in script.walk_revisions())
    except CommandError:
        raise SystemExit("Release migration chain cannot be resolved") from None
    canonical = tuple(zip(reversed(LINEAGE), reversed((None, *LINEAGE[:-1]))))
    if chain != canonical:
        raise SystemExit(f"Expected canonical migration chain: {' -> '.join(LINEAGE)}")

    if args.graph_only:
        print(f"Release migration head: {HEAD}")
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
        if len(current) > 1 or (current and current[0] not in LINEAGE):
            raise SystemExit(f"Refusing to migrate unexpected database revisions: {current}")
        print(f"Verified upgrade input: {current[0] if current else 'empty database'}")
    else:
        expected = args.expected_current or HEAD
        if current != (expected,):
            raise SystemExit(f"Expected database revision {expected}; found {current}")
        print(f"Verified database revision: {expected}")


if __name__ == "__main__":
    main()
