"""Server-side auth, request integrity, and RBAC dependencies."""

import os
import re
from datetime import datetime, timezone
from hashlib import sha256
from secrets import compare_digest
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, joinedload
from starlette.types import Scope

from app.auth.models import Role, RolePermission, User, UserRole
from app.auth.session_models import AuthSession
from app.db import get_db

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_TOKEN_FORMAT = re.compile(r"[A-Za-z0-9_-]{43}")
_ANONYMOUS_AUTH = frozenset({"/api/v1/auth/login", "/api/v1/auth/accept-invitation"})
PUBLIC_ASSETS = {
    "/": "index.html",
    **{f"/{name}": name for name in (
        "styles.css", "app.js", "auth-ui.js", "users.js", "dashboard.js",
        "applications.js", "loans.js", "loan.js", "audit.js",
    )},
}


class CurrentIdentity(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    email: str
    username: str
    roles: list[str]
    permissions: list[str]
    csrf_token: str


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def insecure_local() -> bool:
    return os.environ.get("LOS_AUTH_INSECURE_LOCAL") == "1"


def cookie_name() -> str:
    return "ql_session_dev" if insecure_local() else "__Host-ql_session"


def route_path(scope: Scope) -> str:
    path, root = scope["path"], scope.get("root_path", "")
    if root and (path == root or path.startswith(f"{root}/")):
        return path[len(root):] or "/"
    return path


def require_same_origin(request: Request) -> None:
    """Require a browser Origin that matches the operator's allowed origin."""
    expected = os.environ.get("LOS_AUTH_ORIGIN", "").strip()
    if not expected and insecure_local():
        expected = "http://127.0.0.1:8000"
    try:
        parsed = urlsplit(expected)
        # Also reject invalid ports; the Origin is an exact match, not a prefix.
        parsed.port
        valid = (
            bool(parsed.hostname) and parsed.username is None and parsed.password is None
            and not (parsed.path or parsed.query or parsed.fragment)
            and parsed.geturl() == expected
            and (
                parsed.scheme == "https" and not insecure_local()
                or parsed.scheme == "http" and insecure_local()
                and parsed.hostname in {"127.0.0.1", "localhost", "::1"}
            )
        )
    except ValueError:
        valid = False
    if (
        not valid or request.headers.getlist("origin") != [expected]
        or (insecure_local() and request.headers.getlist("host") != [parsed.netloc])
    ):
        raise HTTPException(403, "Same-origin request required")


def session_token_hash(request: Request) -> str | None:
    token = request.cookies.get(cookie_name(), "")
    return sha256(token.encode("ascii")).hexdigest() if _TOKEN_FORMAT.fullmatch(token) else None


def revoke_user_sessions(db: Session, user_id: UUID) -> None:
    """Delete every session within the caller's transaction. Lock User first."""
    db.execute(delete(AuthSession).where(AuthSession.user_id == user_id))


def usable_account(user: User) -> bool:
    return user.is_active and not user.is_locked and user.deleted_at is None


def identity_for(user: User, csrf_token: str) -> CurrentIdentity:
    roles = [grant.role for grant in user.user_roles if grant.role.is_active]
    return CurrentIdentity(
        id=user.id, email=user.email, username=user.username,
        roles=sorted(role.name for role in roles),
        permissions=sorted({
            grant.permission.name
            for role in roles
            for grant in role.role_permissions
            if grant.permission.is_active
        }),
        csrf_token=csrf_token,
    )


def verify_csrf(request: Request, csrf_token: str) -> None:
    require_same_origin(request)
    sent = request.headers.getlist("x-csrf-token")
    if (len(sent) != 1 or not _TOKEN_FORMAT.fullmatch(sent[0])
            or not compare_digest(sent[0], csrf_token)):
        raise HTTPException(403, "Invalid CSRF token")


def load_current_identity(request: Request, db: Session) -> CurrentIdentity:
    """Re-read identity without request caching, including CSRF on unsafe methods."""
    token_hash = session_token_hash(request)
    if not token_hash:
        raise HTTPException(401, "Authentication required")
    loaded = db.execute(
        select(User, AuthSession.csrf_token)
        .join(AuthSession, AuthSession.user_id == User.id)
        .where(AuthSession.token_hash == token_hash, AuthSession.expires_at > utc_now())
        .options(joinedload(User.user_roles).joinedload(UserRole.role)
                 .joinedload(Role.role_permissions).joinedload(RolePermission.permission))
        .execution_options(populate_existing=True)
    ).unique().one_or_none()
    if loaded is None:
        raise HTTPException(401, "Authentication required")
    user, csrf_token = loaded
    if not usable_account(user):
        raise HTTPException(403, "Account is not eligible")
    if request.method not in _SAFE_METHODS:
        verify_csrf(request, csrf_token)
    return identity_for(user, csrf_token)


def get_current_identity(request: Request, db: Session = Depends(get_db)) -> CurrentIdentity:
    if not hasattr(request.state, "current_identity"):
        request.state.current_identity = load_current_identity(request, db)
    return request.state.current_identity


def require_permission(*names: str):
    """Require all listed live permissions and return the current identity."""
    def check(identity: CurrentIdentity = Depends(get_current_identity)) -> CurrentIdentity:
        if not names or not set(names).issubset(identity.permissions):
            raise HTTPException(403, "Insufficient permission")
        return identity

    return check


def require_lending_admin(identity: CurrentIdentity = Depends(get_current_identity)) -> None:
    if "admin" not in identity.roles:
        raise HTTPException(403, "Insufficient permission")


def guard_private_api(request: Request, db: Session = Depends(get_db)) -> None:
    """Authenticate API routes by default, even if a new router omits a guard."""
    path = route_path(request.scope)
    if request.method == "POST" and path in _ANONYMOUS_AUTH:
        require_same_origin(request)
        token_hash = session_token_hash(request)
        if token_hash:
            # The anonymous POST does not require a session, but do not let a
            # signed-in browser mutate state without its own anti-CSRF token.
            csrf_token = db.scalar(
                select(AuthSession.csrf_token).join(User, AuthSession.user_id == User.id)
                .where(
                    AuthSession.token_hash == token_hash, AuthSession.expires_at > utc_now(),
                    User.is_active, ~User.is_locked, User.deleted_at.is_(None),
                )
            )
            if csrf_token:
                verify_csrf(request, csrf_token)
    elif request.method == "GET" and (path == "/api/v1/health" or path in PUBLIC_ASSETS):
        return
    else:
        get_current_identity(request, db)
