"""SQLAlchemy models for accounts and their RBAC grants.

Import this module before inspecting ``app.db.Base.metadata``. Relationships
expose stored grants; they do not filter inactive users, roles or permissions.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, Index, PrimaryKeyConstraint, String, Text,
    UniqueConstraint, Uuid, false, func, text, true,
)
from sqlalchemy.ext.associationproxy import AssociationProxy, association_proxy
from sqlalchemy.orm import Mapped, declared_attr, mapped_column, relationship, validates

from app.db import Base


class _UUIDKey:
    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4, server_default=text("gen_random_uuid()")
    )


class _Timestamps:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class _Active:
    is_active: Mapped[bool] = mapped_column(server_default=true())


class _Audit:
    @declared_attr
    def created_by_id(cls) -> Mapped[UUID | None]:
        return mapped_column(
            ForeignKey("users.id", name=f"fk_{cls.__tablename__}_created_by_id", ondelete="SET NULL")
        )

    @declared_attr
    def updated_by_id(cls) -> Mapped[UUID | None]:
        return mapped_column(
            ForeignKey("users.id", name=f"fk_{cls.__tablename__}_updated_by_id", ondelete="SET NULL")
        )


class User(_UUIDKey, _Timestamps, _Active, _Audit, Base):
    __tablename__ = "users"
    __table_args__ = (
        PrimaryKeyConstraint(name="pk_users"),
        UniqueConstraint("username", name="uq_users_username"),
        Index("ux_users_email_lower", func.lower(text("email")), unique=True),
        CheckConstraint("deleted_at IS NULL OR NOT is_active", name="ck_users_deleted_inactive"),
    )

    email: Mapped[str] = mapped_column(String(255))
    username: Mapped[str] = mapped_column(String(150))
    hashed_password: Mapped[str] = mapped_column(Text)
    is_locked: Mapped[bool] = mapped_column(server_default=false())
    last_login: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    phone: Mapped[str | None] = mapped_column(String(32))
    locale: Mapped[str | None] = mapped_column(String(10))
    last_password_reset: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_by: Mapped[User | None] = relationship(
        remote_side="User.id", foreign_keys="User.created_by_id", backref="created_users"
    )
    updated_by: Mapped[User | None] = relationship(
        remote_side="User.id", foreign_keys="User.updated_by_id", backref="updated_users"
    )

    user_roles: Mapped[list[UserRole]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    roles: AssociationProxy[list[Role]] = association_proxy(
        "user_roles", "role", creator=lambda role: UserRole(role=role)
    )

    @validates("email")
    def _strip_email(self, _, value: str) -> str:
        return value.strip()


class Role(_UUIDKey, _Timestamps, _Active, _Audit, Base):
    __tablename__ = "roles"
    __table_args__ = (
        PrimaryKeyConstraint(name="pk_roles"),
        UniqueConstraint("name", name="uq_roles_name"),
    )

    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)

    created_by: Mapped[User | None] = relationship(foreign_keys="Role.created_by_id")
    updated_by: Mapped[User | None] = relationship(foreign_keys="Role.updated_by_id")

    user_roles: Mapped[list[UserRole]] = relationship(
        back_populates="role", cascade="all, delete-orphan", passive_deletes=True
    )
    users: AssociationProxy[list[User]] = association_proxy(
        "user_roles", "user", creator=lambda user: UserRole(user=user)
    )
    role_permissions: Mapped[list[RolePermission]] = relationship(
        back_populates="role", cascade="all, delete-orphan", passive_deletes=True
    )
    permissions: AssociationProxy[list[Permission]] = association_proxy(
        "role_permissions", "permission",
        creator=lambda permission: RolePermission(permission=permission),
    )


class Permission(_UUIDKey, _Timestamps, _Active, _Audit, Base):
    __tablename__ = "permissions"
    __table_args__ = (
        PrimaryKeyConstraint(name="pk_permissions"),
        UniqueConstraint("name", name="uq_permissions_name"),
    )

    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)

    created_by: Mapped[User | None] = relationship(foreign_keys="Permission.created_by_id")
    updated_by: Mapped[User | None] = relationship(foreign_keys="Permission.updated_by_id")

    role_permissions: Mapped[list[RolePermission]] = relationship(
        back_populates="permission", cascade="all, delete-orphan", passive_deletes=True
    )
    roles: AssociationProxy[list[Role]] = association_proxy(
        "role_permissions", "role", creator=lambda role: RolePermission(role=role)
    )


class UserRole(_UUIDKey, Base):
    __tablename__ = "user_roles"
    __table_args__ = (
        PrimaryKeyConstraint(name="pk_user_roles"),
        UniqueConstraint("user_id", "role_id", name="uq_user_roles_user_id_role_id"),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", name="fk_user_roles_user_id", ondelete="CASCADE")
    )
    role_id: Mapped[UUID] = mapped_column(
        ForeignKey("roles.id", name="fk_user_roles_role_id", ondelete="CASCADE"), index=True
    )
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped[User] = relationship(back_populates="user_roles")
    role: Mapped[Role] = relationship(back_populates="user_roles")


class RolePermission(_UUIDKey, Base):
    __tablename__ = "role_permissions"
    __table_args__ = (
        PrimaryKeyConstraint(name="pk_role_permissions"),
        UniqueConstraint("role_id", "permission_id", name="uq_role_permissions_role_id_permission_id"),
    )

    role_id: Mapped[UUID] = mapped_column(
        ForeignKey("roles.id", name="fk_role_permissions_role_id", ondelete="CASCADE")
    )
    permission_id: Mapped[UUID] = mapped_column(
        ForeignKey("permissions.id", name="fk_role_permissions_permission_id", ondelete="CASCADE"),
        index=True,
    )
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    role: Mapped[Role] = relationship(back_populates="role_permissions")
    permission: Mapped[Permission] = relationship(back_populates="role_permissions")
