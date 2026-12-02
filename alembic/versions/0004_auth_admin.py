"""Add controlled invitations and durable user management audit events.

Revision ID: 0004_auth_admin
Revises: 0003_auth_sessions
"""

import sqlalchemy as sa
from alembic import op

revision = "0004_auth_admin"
down_revision = "0003_auth_sessions"
branch_labels = None
depends_on = None


def _id():
    return sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False)


def _created_at():
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def upgrade():
    op.create_table(
        "auth_user_invitations",
        _id(),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("username", sa.String(150), nullable=False),
        sa.Column("role_id", sa.Uuid(), sa.ForeignKey(
            "roles.id", name="fk_auth_user_invitations_role_id", ondelete="SET NULL"
        )),
        sa.Column("created_by_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        _created_at(),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("id", name="pk_auth_user_invitations"),
        sa.UniqueConstraint("token_hash", name="uq_auth_user_invitations_token_hash"),
        sa.CheckConstraint("expires_at > created_at", name="ck_auth_user_invitations_expiry"),
    )
    for column, suffix in (("email", "email"), ("username", "username"), ("created_by_id", "created_by")):
        op.create_index(f"ix_auth_user_invitations_{suffix}", "auth_user_invitations", [column])
    op.create_table(
        "auth_user_admin_audit",
        _id(),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("role", sa.String(100)),
        sa.Column("is_active", sa.Boolean()),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name="pk_auth_user_admin_audit"),
    )
    op.create_index("ix_auth_user_admin_audit_target", "auth_user_admin_audit", ["target_id"])


def downgrade():
    op.drop_table("auth_user_admin_audit")
    op.drop_table("auth_user_invitations")
