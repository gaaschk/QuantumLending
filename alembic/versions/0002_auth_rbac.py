"""Create the auth and RBAC tables.

Revision ID: 0002_auth_rbac
Revises: 0001_baseline

Requires PostgreSQL 13+ for gen_random_uuid(). This revision seeds no data.
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_auth_rbac"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def _id():
    return sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False)


def _timestamp(name):
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)


def _active():
    return sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False)


def _actor_columns(table):
    return [
        sa.Column(
            name,
            sa.Uuid(),
            sa.ForeignKey("users.id", name=f"fk_{table}_{name}", ondelete="SET NULL"),
        )
        for name in ("created_by_id", "updated_by_id")
    ]


def upgrade():
    op.create_table(
        "users",
        _id(),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("username", sa.String(150), nullable=False),
        sa.Column("hashed_password", sa.Text(), nullable=False),
        _active(),
        sa.Column("is_locked", sa.Boolean(), server_default=sa.false(), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.Column("last_login", sa.DateTime(timezone=True)),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("phone", sa.String(32)),
        sa.Column("locale", sa.String(10)),
        sa.Column("last_password_reset", sa.DateTime(timezone=True)),
        *_actor_columns("users"),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("username", name="uq_users_username"),
        sa.CheckConstraint("deleted_at IS NULL OR NOT is_active", name="ck_users_deleted_inactive"),
    )
    op.create_index("ux_users_email_lower", "users", [sa.text("lower(email)")], unique=True)

    for table in ("roles", "permissions"):
        op.create_table(
            table,
            _id(),
            sa.Column("name", sa.String(100), nullable=False),
            sa.Column("description", sa.Text()),
            _active(),
            _timestamp("created_at"),
            _timestamp("updated_at"),
            *_actor_columns(table),
            sa.PrimaryKeyConstraint("id", name=f"pk_{table}"),
            sa.UniqueConstraint("name", name=f"uq_{table}_name"),
        )

    for table, pairs in (
        ("user_roles", (("user_id", "users"), ("role_id", "roles"))),
        ("role_permissions", (("role_id", "roles"), ("permission_id", "permissions"))),
    ):
        first, second = (column for column, _ in pairs)
        op.create_table(
            table,
            _id(),
            *(
                sa.Column(
                    column,
                    sa.Uuid(),
                    sa.ForeignKey(f"{parent}.id", name=f"fk_{table}_{column}", ondelete="CASCADE"),
                    nullable=False,
                )
                for column, parent in pairs
            ),
            _timestamp("assigned_at"),
            sa.PrimaryKeyConstraint("id", name=f"pk_{table}"),
            sa.UniqueConstraint(first, second, name=f"uq_{table}_{first}_{second}"),
        )
        op.create_index(f"ix_{table}_{second}", table, [second])


def downgrade():
    for table in ("role_permissions", "user_roles", "permissions", "roles", "users"):
        op.drop_table(table)
