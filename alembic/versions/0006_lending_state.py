"""Persist the synthetic lending portfolio and its audit trail."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006_lending_state"
down_revision = "0005_invitation_smtp"
branch_labels = None
depends_on = None


def upgrade() -> None:
    table = op.create_table(
        "lending_state",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("demo_date", sa.Date(), nullable=True),
        sa.Column("portfolio", JSONB(), nullable=False),
        sa.Column("audit", JSONB(), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_lending_state_singleton"),
    )
    op.execute(table.insert().inline().values(
        id=1, portfolio=sa.text("'{}'::jsonb"), audit=sa.text("'[]'::jsonb"),
    ))


def downgrade() -> None:
    raise RuntimeError("Refusing to drop persisted lending data. Use a verified PostgreSQL restore.")
