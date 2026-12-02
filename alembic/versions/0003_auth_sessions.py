"""Add revocable auth sessions and login throttles.

Revision ID: 0003_auth_sessions
Revises: 0002_auth_rbac
"""

import sqlalchemy as sa
from alembic import op

revision = "0003_auth_sessions"
down_revision = "0002_auth_rbac"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "auth_sessions",
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("csrf_token", sa.String(length=43), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("token_hash", name="pk_auth_sessions"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_auth_sessions_user_id", ondelete="CASCADE",
        ),
        sa.CheckConstraint("expires_at > created_at", name="ck_auth_sessions_lifetime"),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])
    op.create_index("ix_auth_sessions_expires_at", "auth_sessions", ["expires_at"])

    op.create_table(
        "auth_login_throttles",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("key", name="pk_auth_login_throttles"),
        sa.CheckConstraint("attempts > 0", name="ck_auth_login_throttles_attempts"),
    )
    op.create_index("ix_auth_login_throttles_window", "auth_login_throttles", ["window_start"])


def downgrade() -> None:
    op.drop_table("auth_login_throttles")
    op.drop_table("auth_sessions")
