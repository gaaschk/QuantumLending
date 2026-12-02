"""Persistent one-use invitations and account management audit events."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, Index, PrimaryKeyConstraint, String,
    UniqueConstraint, Uuid, func, text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class UserInvitation(Base):
    __tablename__ = "auth_user_invitations"
    __table_args__ = (
        PrimaryKeyConstraint(name="pk_auth_user_invitations"),
        UniqueConstraint("token_hash", name="uq_auth_user_invitations_token_hash"),
        CheckConstraint(
            "expires_at > created_at", name="ck_auth_user_invitations_expiry"
        ),
        Index("ix_auth_user_invitations_email", "email"),
        Index("ix_auth_user_invitations_username", "username"),
        Index("ix_auth_user_invitations_created_by", "created_by_id"),
    )

    # The invitation ID becomes the user ID on redemption.
    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    email: Mapped[str] = mapped_column(String(255))
    username: Mapped[str] = mapped_column(String(150))
    role_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("roles.id", name="fk_auth_user_invitations_role_id", ondelete="SET NULL")
    )
    # Preserve issuer attribution if the issuer record is removed.
    created_by_id: Mapped[UUID] = mapped_column(Uuid)
    token_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserAdminAudit(Base):
    __tablename__ = "auth_user_admin_audit"
    __table_args__ = (
        PrimaryKeyConstraint(name="pk_auth_user_admin_audit"),
        Index("ix_auth_user_admin_audit_target", "target_id"),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )
    # Store identifiers without foreign keys so account removal cannot erase history.
    actor_id: Mapped[UUID] = mapped_column(Uuid)
    target_id: Mapped[UUID] = mapped_column(Uuid)
    action: Mapped[str] = mapped_column(String(32))
    role: Mapped[str | None] = mapped_column(String(100))
    is_active: Mapped[bool | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
