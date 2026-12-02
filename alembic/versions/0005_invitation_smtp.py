"""Store administrator-managed SMTP settings and encrypted credentials."""

from alembic import op
import sqlalchemy as sa

revision = "0005_invitation_smtp"
down_revision = "0004_auth_admin"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "invitation_smtp_settings",
        sa.Column("id", sa.Integer(), autoincrement=False, primary_key=True),
        sa.Column("host", sa.String(253), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("username", sa.String(254), nullable=False),
        sa.Column("sender", sa.String(254), nullable=False),
        sa.Column("password_ciphertext", sa.Text(), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_invitation_smtp_singleton"),
    )


def downgrade() -> None:
    op.drop_table("invitation_smtp_settings")
