"""baseline: Phase 1 schema marker (no domain tables yet)

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-01

Phase 1 lands the persistence foundation only. Domain state still lives in
the in-memory ``StoreIndex``; the sole effect of this migration is the
``alembic_version`` bookkeeping table Alembic itself maintains, proving the
migration pipeline runs end to end. Phase 2 migrations will create the real
tables (borrowers, applications, loans, payments, documents, notifications,
audit log) on top of this baseline.
"""

from __future__ import annotations

from typing import Sequence, Union

# revision identifiers, used by Alembic.
revision: str = "0001_baseline"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nothing to create yet: alembic_version is the schema marker.
    pass


def downgrade() -> None:
    pass
