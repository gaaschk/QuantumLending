"""Transactional staff account management. Callers authenticate before writes."""

from datetime import datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, selectinload

from app.auth.admin_models import UserAdminAudit, UserInvitation
from app.auth.dependencies import revoke_user_sessions, utc_now
from app.auth.models import Permission, Role, RolePermission, User, UserRole
from app.auth.passwords import hash_password

BuiltinRole = Literal["admin", "editor", "viewer"]
_BUILTIN_ROLES = ("admin", "editor", "viewer")
_INVITE_LIFETIME = timedelta(hours=24)


def lock_admin_writes(db: Session) -> None:
    # Serialize management mutations and invitation redemption before reading
    # account state. At PostgreSQL's READ COMMITTED isolation, the next SELECT
    # sees the previous management transaction's committed changes.
    db.execute(text("SELECT pg_advisory_xact_lock(1363952961, 12)"))


def _audit(
    db: Session, actor_id: UUID, target_id: UUID, action: str, *,
    role: str | None = None, is_active: bool | None = None,
) -> None:
    db.add(UserAdminAudit(
        actor_id=actor_id, target_id=target_id, action=action, role=role, is_active=is_active,
    ))


def _live_invitation(now: datetime):
    return (
        UserInvitation.consumed_at.is_(None),
        UserInvitation.revoked_at.is_(None),
        UserInvitation.expires_at > now,
    )


def _active_role(db: Session, name: BuiltinRole) -> Role:
    role = db.scalar(select(Role).where(Role.name == name, Role.is_active.is_(True)))
    if role is None:
        raise HTTPException(400, "Role is not available.")
    return role


def list_users(db: Session) -> list[User]:
    return list(db.scalars(
        select(User).where(User.deleted_at.is_(None)).order_by(User.username)
        .options(selectinload(User.user_roles).selectinload(UserRole.role))
    ))


def create_invitation(
    db: Session, actor_id: UUID, *, email: str, username: str, role_name: BuiltinRole,
) -> str:
    role = _active_role(db, role_name)
    if db.scalar(select(User.id).where(
        or_(func.lower(User.email) == email, User.username == username)
    ).limit(1)) is not None:
        raise HTTPException(409, "An account already uses this email or username.")

    now = utc_now()
    pending = db.scalars(select(UserInvitation).where(
        *_live_invitation(now),
        or_(UserInvitation.email == email, UserInvitation.username == username),
    )).all()
    for invite in pending:
        if invite.email != email or invite.username != username:
            raise HTTPException(409, "A pending invitation uses this email or username.")
        invite.revoked_at = now
        _audit(db, actor_id, invite.id, "invitation_revoked")

    token = token_urlsafe(32)
    invite = UserInvitation(
        email=email, username=username, role_id=role.id, created_by_id=actor_id,
        token_hash=sha256(token.encode("ascii")).hexdigest(),
        created_at=now, expires_at=now + _INVITE_LIFETIME,
    )
    db.add(invite)
    db.flush()
    _audit(db, actor_id, invite.id, "invitation_created", role=role.name)
    db.commit()
    return token


def invitation_history(db: Session, offset: int, limit: int):
    return db.execute(
        select(
            UserInvitation.id, UserInvitation.email, UserInvitation.username,
            Role.name.label("role"), UserInvitation.created_at, UserInvitation.expires_at,
            UserInvitation.consumed_at, UserInvitation.revoked_at,
        ).outerjoin(Role, Role.id == UserInvitation.role_id)
        .order_by(UserInvitation.created_at.desc(), UserInvitation.id.desc())
        .offset(offset).limit(limit)
    ).mappings().all()


def resend_invitation(db: Session, actor_id: UUID, invite: UserInvitation) -> str:
    now = utc_now()
    if invite.consumed_at is not None or invite.revoked_at is not None:
        raise HTTPException(409, "Only pending or expired invitations can be resent.")
    role = db.get(Role, invite.role_id) if invite.role_id is not None else None
    if role is None or not role.is_active or role.name not in _BUILTIN_ROLES:
        raise HTTPException(409, "The original role is no longer available.")
    if not _can_provision(db, invite.created_by_id):
        raise HTTPException(409, "The original issuer no longer has permission. Create a new invitation.")
    identity_fields = or_(UserInvitation.email == invite.email, UserInvitation.username == invite.username)
    if db.scalar(select(User.id).where(
        or_(func.lower(User.email) == invite.email, User.username == invite.username)
    ).limit(1)) is not None or db.scalar(select(UserInvitation.id).where(
        UserInvitation.id != invite.id, *_live_invitation(now), identity_fields,
    ).limit(1)) is not None:
        raise HTTPException(409, "An account or another active invitation uses this email or username.")
    if db.scalar(select(UserAdminAudit.id).where(
        UserAdminAudit.target_id == invite.id, UserAdminAudit.action == "invitation_resent",
        UserAdminAudit.created_at >= now - timedelta(minutes=1),
    ).limit(1)) is not None:
        raise HTTPException(429, "Please wait a minute before resending this invitation.")

    token = token_urlsafe(32)
    invite.token_hash = sha256(token.encode("ascii")).hexdigest()
    invite.expires_at = now + _INVITE_LIFETIME
    _audit(db, actor_id, invite.id, "invitation_resent", role=role.name)
    db.commit()
    return token



def replace_invitation_email(db: Session, actor_id: UUID, invite: UserInvitation, email: str) -> str:
    """Revoke and replace a pending invitation atomically under the admin write lock."""
    now = utc_now()
    if invite.consumed_at is not None or invite.revoked_at is not None or invite.expires_at <= now:
        raise HTTPException(409, "Only pending invitations can be edited.")
    if invite.email == email:
        raise HTTPException(422, "Enter a different email address.")
    role = db.get(Role, invite.role_id) if invite.role_id is not None else None
    if role is None or not role.is_active or role.name not in _BUILTIN_ROLES:
        raise HTTPException(409, "The original role is no longer available.")
    if not _can_provision(db, invite.created_by_id):
        raise HTTPException(409, "The original issuer no longer has permission. Create a new invitation.")
    if db.scalar(select(User.id).where(
        or_(func.lower(User.email) == email, User.username == invite.username),
    ).limit(1)) is not None or db.scalar(select(UserInvitation.id).where(
        UserInvitation.id != invite.id, *_live_invitation(now),
        or_(UserInvitation.email == email, UserInvitation.username == invite.username),
    ).limit(1)) is not None:
        raise HTTPException(409, "An account or another pending invitation uses this email or username.")

    # Keep the previous address in history. Revoking the old row also makes
    # actions from stale admin tabs fail rather than send to a changed recipient.
    invite.revoked_at = now
    token = token_urlsafe(32)
    replacement = UserInvitation(
        email=email, username=invite.username, role_id=role.id, created_by_id=invite.created_by_id,
        token_hash=sha256(token.encode("ascii")).hexdigest(),
        created_at=now, expires_at=now + _INVITE_LIFETIME,
    )
    db.add(replacement)
    db.flush()
    _audit(db, actor_id, invite.id, "invitation_revoked", role=role.name)
    _audit(db, actor_id, replacement.id, "invitation_email_changed", role=role.name)
    db.commit()
    return token


def _can_provision(db: Session, user_id: UUID) -> bool:
    names = set(db.scalars(
        select(Permission.name).select_from(User)
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .join(Permission, Permission.id == RolePermission.permission_id)
        .where(
            User.id == user_id, User.is_active.is_(True), User.is_locked.is_(False),
            User.deleted_at.is_(None), Role.is_active.is_(True), Permission.is_active.is_(True),
            Permission.name.in_(("write_users", "assign_roles")),
        )
    ))
    return names == {"write_users", "assign_roles"}


def _invalid_invitation() -> HTTPException:
    return HTTPException(400, "Invalid or expired invitation.")


def accept_invitation(db: Session, *, token: str, password: str) -> None:
    token_hash = sha256(token.encode("ascii")).hexdigest()
    # A random anonymous request must not acquire the global write lock or
    # trigger Argon2id. Repeat the lookup after locking to reject concurrent use.
    if db.scalar(select(UserInvitation.id).where(
        UserInvitation.token_hash == token_hash, *_live_invitation(utc_now())
    )) is None:
        raise _invalid_invitation()
    db.rollback()
    password_hash = hash_password(password)
    lock_admin_writes(db)
    invite = db.scalar(select(UserInvitation).where(
        UserInvitation.token_hash == token_hash, *_live_invitation(utc_now())
    ))
    if invite is None or not _can_provision(db, invite.created_by_id):
        raise _invalid_invitation()
    role = db.scalar(select(Role).where(
        Role.id == invite.role_id, Role.name.in_(_BUILTIN_ROLES), Role.is_active.is_(True),
    ))
    if role is None:
        raise _invalid_invitation()

    now = utc_now()
    if invite.expires_at <= now:
        raise _invalid_invitation()
    # The bootstrap CLI does not use our advisory lock. Let the database
    # arbitrate any account identity collision rather than overwrite credentials.
    user_id = db.scalar(insert(User).values(
        id=invite.id, email=invite.email, username=invite.username,
        hashed_password=password_hash, created_by_id=invite.created_by_id,
    ).on_conflict_do_nothing().returning(User.id))
    if user_id is None:
        raise _invalid_invitation()
    db.add(UserRole(user_id=user_id, role_id=role.id))
    invite.consumed_at = now
    _audit(db, user_id, user_id, "invitation_accepted", role=role.name, is_active=True)
    db.commit()


def _other_active_admin(db: Session, user_id: UUID) -> bool:
    return db.scalar(
        select(User.id).join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            User.id != user_id, User.is_active.is_(True), User.is_locked.is_(False),
            User.deleted_at.is_(None), Role.name == "admin", Role.is_active.is_(True),
        ).limit(1)
    ) is not None


def update_user(
    db: Session, actor_id: UUID, user_id: UUID, *,
    is_active: bool | None, role_name: BuiltinRole | None,
) -> User:
    target = db.scalar(select(User).where(
        User.id == user_id, User.deleted_at.is_(None)
    ).with_for_update())
    if target is None:
        raise HTTPException(404, "User not found.")

    grants = list(target.roles)
    role = _active_role(db, role_name) if role_name is not None else None
    changes_role = role is not None and grants != [role]
    changes_status = is_active is not None and target.is_active != is_active
    if target.id == actor_id and (changes_role or is_active is False):
        raise HTTPException(403, "You cannot change your own role or deactivate your own account.")
    removes_admin = (changes_role and role_name != "admin") or is_active is False
    if (
        removes_admin and target.is_active and not target.is_locked
        and any(grant.name == "admin" and grant.is_active for grant in grants)
        and not _other_active_admin(db, target.id)
    ):
        raise HTTPException(409, "The last active administrator cannot be removed.")

    if changes_role:
        # Preserve an existing grant for the chosen role. Replacing it with a
        # new row can violate the unique membership constraint before deletion.
        target.user_roles[:] = [grant for grant in target.user_roles if grant.role_id == role.id]
        if not target.user_roles:
            target.roles.append(role)
        _audit(db, actor_id, target.id, "role_changed", role=role.name)
    if changes_status:
        target.is_active = is_active
        action = "user_reactivated" if is_active else "user_deactivated"
        _audit(db, actor_id, target.id, action, is_active=is_active)
    if changes_role or changes_status:
        target.updated_by_id = actor_id
        revoke_user_sessions(db, target.id)
        now = utc_now()
        for invite in db.scalars(select(UserInvitation).where(
            UserInvitation.created_by_id == target.id, *_live_invitation(now)
        )):
            invite.revoked_at = now
            _audit(db, actor_id, invite.id, "invitation_revoked")
    db.commit()
    return target
