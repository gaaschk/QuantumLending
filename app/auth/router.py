"""Sign in, inspect the current session, and revoke the current session."""

from datetime import timedelta
from hashlib import sha256
from secrets import token_urlsafe

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.auth.dependencies import (
    CurrentIdentity, cookie_name, get_current_identity, identity_for, insecure_local,
    require_same_origin, session_token_hash, usable_account, utc_now,
)
from app.auth.models import User
from app.auth.passwords import MAX_PASSWORD_LENGTH, verify_password
from app.auth.session_models import AuthSession
from app.auth.throttle import reserve_login
from app.db import get_db

router = APIRouter(prefix="/auth", tags=["auth"])
SESSION_SECONDS = 8 * 60 * 60
_INVALID = "Invalid email or password"


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=1, max_length=255)
    password: SecretStr = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


def _invalid_credentials() -> HTTPException:
    return HTTPException(401, _INVALID)


@router.post("/login", dependencies=[Depends(require_same_origin)])
def login(
    payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db),
) -> CurrentIdentity:
    email = payload.email.strip()
    if (email.count("@") != 1 or email.startswith("@") or email.endswith("@")
            or any(char.isspace() or not char.isprintable() for char in email)):
        raise _invalid_credentials()
    try:
        email.encode("utf-8")
    except UnicodeError:
        raise _invalid_credentials() from None

    retry_after = reserve_login(db, email, request.client.host if request.client else "", utc_now())
    if retry_after is not None:
        raise HTTPException(429, "Too many sign-in attempts", headers={"Retry-After": str(retry_after)})

    credentials = db.execute(
        select(User.id, User.hashed_password)
        .where(func.lower(User.email) == func.lower(email))
    ).one_or_none()
    # Do not hold a connection or the user's row lock during Argon2 work.
    db.rollback()
    original_hash = credentials.hashed_password if credentials else None
    if not verify_password(original_hash, payload.password.get_secret_value()) or credentials is None:
        raise _invalid_credentials()

    # Serialize issuance with account/role changes and recheck after acquiring the lock.
    user = db.scalar(select(User).where(User.id == credentials.id).with_for_update())
    if user is None or not usable_account(user) or user.hashed_password != original_hash:
        raise _invalid_credentials()

    now = utc_now()
    token, csrf_token = token_urlsafe(32), token_urlsafe(32)
    stale = (
        select(AuthSession.token_hash)
        .where(AuthSession.expires_at <= now)
        .order_by(AuthSession.expires_at)
        .limit(64)
        .with_for_update(skip_locked=True)
    )
    db.execute(delete(AuthSession).where(AuthSession.token_hash.in_(stale)))
    old_token = session_token_hash(request)
    if old_token:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == old_token))
    db.add(AuthSession(
        token_hash=sha256(token.encode("ascii")).hexdigest(), user_id=user.id,
        csrf_token=csrf_token, created_at=now, expires_at=now + timedelta(seconds=SESSION_SECONDS),
    ))
    user.last_login = now
    identity = identity_for(user, csrf_token)
    db.commit()
    response.set_cookie(
        cookie_name(), token, max_age=SESSION_SECONDS, path="/", secure=not insecure_local(),
        httponly=True, samesite="strict",
    )
    return identity


@router.get("/me")
def current_identity(identity: CurrentIdentity = Depends(get_current_identity)) -> CurrentIdentity:
    return identity


@router.post("/logout", status_code=204, response_class=Response)
def logout(
    request: Request, db: Session = Depends(get_db),
    _identity: CurrentIdentity = Depends(get_current_identity),
) -> Response:
    db.execute(delete(AuthSession).where(AuthSession.token_hash == session_token_hash(request)))
    db.commit()
    response = Response(status_code=204)
    response.delete_cookie(
        cookie_name(), path="/", secure=not insecure_local(), httponly=True, samesite="strict",
    )
    return response
