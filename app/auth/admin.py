"""Same-origin user management and staff invitation endpoints."""

from datetime import datetime
from email.errors import HeaderParseError
from email.headerregistry import Address
import json
import re
from typing import Annotated, Literal, TypeVar
from uuid import UUID

from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError, field_validator, model_validator
from sqlalchemy.orm import Session

from app.auth import admin_service as service
from app.auth.admin_models import UserInvitation
from app.auth.dependencies import (
    CurrentIdentity, get_current_identity, load_current_identity, require_permission,
    require_lending_admin, require_same_origin, utc_now,
)
from app.auth.invitation_mail import InvitationMailer, InvitationSMTPSettings, cipher, relay_allowlist, valid_credential
from app.auth.models import User
from app.auth.passwords import validate_new_password
from app.db import get_db

router = APIRouter()
Db = Annotated[Session, Depends(get_db)]
_NO_STORE = {"Cache-Control": "no-store"}
_BodyModel = TypeVar("_BodyModel", bound=BaseModel)
_PROVISION_PERMISSIONS = ("write_users", "assign_roles")


class _UserSummary(BaseModel):
    id: UUID
    email: str
    username: str
    is_active: bool
    roles: list[str]


class _UserList(BaseModel):
    users: list[_UserSummary]


class _InvitationToken(BaseModel):
    token: str | None = None
    email_status: Literal["accepted", "unconfirmed"] | None = None


class _InvitationSummary(BaseModel):
    id: UUID
    email: str
    username: str
    role: str | None
    created_at: datetime
    expires_at: datetime
    status: Literal["pending", "accepted", "expired", "revoked"]


class _InvitationList(BaseModel):
    invitations: list[_InvitationSummary]
    has_more: bool


class _SMTPWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(strict=True, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=254)
    sender: str = Field(min_length=1, max_length=254)
    password: str | None = Field(default=None, min_length=1, max_length=1024,
                                 repr=False, json_schema_extra={"writeOnly": True})


class _SMTPView(BaseModel):
    host: str = ""
    port: int = 465
    username: str = ""
    sender: str = ""
    has_password: bool = False
    email_enabled: bool = False
    allowed_relays: list[str]
    editable: bool


class _InvitationEmail(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: str = Field(min_length=1, max_length=255)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        value = value.lower()
        if len(value) > 255 or not value.isprintable() or not re.fullmatch(r"[^@\s]+@[^@\s]+", value):
            raise ValueError("Invalid email")
        return value


class _InvitationCreate(_InvitationEmail):
    username: str = Field(min_length=1, max_length=150)
    role: service.BuiltinRole
    send_email: StrictBool = False

    @field_validator("username")
    @classmethod
    def valid_username(cls, value: str) -> str:
        if not value.isprintable():
            raise ValueError("Invalid username")
        return value


class _InvitationAccept(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]{43}$")
    password: str = Field(min_length=12, max_length=256, json_schema_extra={"writeOnly": True})


class _UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: StrictBool | None = None
    role: service.BuiltinRole | None = None

    @model_validator(mode="after")
    def require_change_fields(self):
        if not self.model_fields_set or any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("Supply at least one non-null field")
        return self


def _json_body_schema(model: type[BaseModel]) -> dict:
    return {"requestBody": {
        "required": True, "content": {"application/json": {"schema": model.model_json_schema()}}
    }}


async def _private_json(request: Request, model: type[_BodyModel]) -> _BodyModel:
    # FastAPI's standard validation response can echo invalid input. Never pass
    # invitation requests or validation errors that contain inputs to that handler.
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(415, "Expected application/json.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 8192:
            raise HTTPException(413, "Request body is too large.")
        body.extend(chunk)
    try:
        return model.model_validate(json.loads(body))
    except (ValidationError, ValueError, RecursionError):
        raise HTTPException(422, "Invalid invitation request.", headers=_NO_STORE) from None


async def _invitation_create_body(request: Request) -> _InvitationCreate:
    return await _private_json(request, _InvitationCreate)


async def _invitation_email_body(request: Request) -> _InvitationEmail:
    return await _private_json(request, _InvitationEmail)


async def _invitation_accept_body(request: Request) -> _InvitationAccept:
    body = await _private_json(request, _InvitationAccept)
    try:
        validate_new_password(body.password)
    except ValueError:
        raise HTTPException(422, "Password does not meet requirements.", headers=_NO_STORE) from None
    return body


def _authorize_write(
    request: Request, db: Session, actor: CurrentIdentity, required: set[str],
) -> None:
    if not required.issubset(actor.permissions):
        raise HTTPException(403, "Insufficient permission.")
    service.lock_admin_writes(db)
    # The global guard can authenticate before this transaction gets the lock.
    # Check the cookie and permissions live: an earlier writer may have revoked
    # this actor's session while they waited.
    if not required.issubset(load_current_identity(request, db).permissions):
        raise HTTPException(403, "Insufficient permission.")


def _summary(user: User) -> _UserSummary:
    return _UserSummary(
        id=user.id, email=user.email, username=user.username, is_active=user.is_active,
        roles=sorted(role.name for role in user.roles if role.is_active),
    )


@router.get("/admin/users")
def list_users(
    db: Db, response: Response, _: Annotated[CurrentIdentity, Depends(require_permission("read_users"))],
) -> _UserList:
    response.headers.update(_NO_STORE)
    return _UserList(users=[_summary(user) for user in service.list_users(db)])


def _smtp_view(settings: InvitationSMTPSettings | None) -> _SMTPView:
    relays = sorted(relay_allowlist())
    try:
        cipher()
        editable = bool(relays)
    except ValueError:
        editable = False
    response = _SMTPView(allowed_relays=relays, editable=editable)
    if settings:
        response.host = settings.host
        response.port = settings.port
        response.username = settings.username
        response.sender = settings.sender
        response.has_password = bool(settings.password_ciphertext)
        try:
            InvitationMailer.from_settings(settings)
        except (HeaderParseError, ValueError, IndexError, InvalidToken):
            pass
        else:
            response.email_enabled = True
    return response


@router.get("/admin/invitation-smtp", dependencies=[Depends(require_lending_admin)])
def read_invitation_smtp(db: Db, response: Response) -> _SMTPView:
    response.headers.update(_NO_STORE)
    return _smtp_view(db.get(InvitationSMTPSettings, 1))


async def _smtp_body(request: Request) -> _SMTPWrite:
    return await _private_json(request, _SMTPWrite)


@router.put(
    "/admin/invitation-smtp", dependencies=[Depends(require_lending_admin)],
    openapi_extra=_json_body_schema(_SMTPWrite),
)
def write_invitation_smtp(
    db: Db, request: Request, response: Response,
    body: Annotated[_SMTPWrite, Depends(_smtp_body)],
) -> _SMTPView:
    service.lock_admin_writes(db)
    # Re-read the role under the same lock used by staff management changes.
    if "admin" not in load_current_identity(request, db).roles:
        raise HTTPException(403, "Insufficient permission.")
    try:
        encryption = cipher()
    except ValueError:
        raise HTTPException(503, "SMTP credential storage is not configured.") from None
    host = body.host.strip().lower()
    if f"{host}:{body.port}" not in relay_allowlist():
        raise HTTPException(422, "Select an approved SMTP relay.")
    try:
        sender = Address(addr_spec=body.sender.strip())
        if not sender.username or not sender.domain:
            raise ValueError
    except (HeaderParseError, ValueError, IndexError):
        raise HTTPException(422, "Enter a valid sender email address.") from None
    username = body.username.strip()
    if not valid_credential(username) or (body.password is not None and not valid_credential(body.password)):
        raise HTTPException(422, "Invalid SMTP credentials.")
    settings = db.get(InvitationSMTPSettings, 1)
    if body.password is None and (
        settings is None or (settings.host, settings.port, settings.username) != (host, body.port, username)
    ):
        raise HTTPException(422, "Enter a password for this SMTP relay and username.")
    if settings is None:
        settings = InvitationSMTPSettings(id=1)
        db.add(settings)
    settings.host, settings.port, settings.username, settings.sender = host, body.port, username, sender.addr_spec
    if body.password is not None:
        settings.password_ciphertext = encryption.encrypt(body.password.encode()).decode("ascii")
    else:
        try:
            retained = encryption.decrypt(settings.password_ciphertext.encode("ascii")).decode("utf-8")
            if not valid_credential(retained):
                raise ValueError
        except (InvalidToken, ValueError):
            raise HTTPException(422, "Re-enter the SMTP password.") from None
    result = _smtp_view(settings)
    db.commit()
    response.headers.update(_NO_STORE)
    return result


@router.get("/admin/invitations")
def list_invitations(
    db: Db, response: Response,
    _: Annotated[CurrentIdentity, Depends(require_permission(*_PROVISION_PERMISSIONS))],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> _InvitationList:
    response.headers.update(_NO_STORE)
    now = utc_now()
    records = service.invitation_history(db, offset, limit + 1)
    invitations = []
    for record in records[:limit]:
        if record["consumed_at"] is not None:
            status = "accepted"
        elif record["revoked_at"] is not None:
            status = "revoked"
        else:
            status = "expired" if record["expires_at"] <= now else "pending"
        invitations.append(_InvitationSummary.model_validate(dict(record, status=status)))
    return _InvitationList(invitations=invitations, has_more=len(records) > limit)


def _invitation_recipient(email: str) -> Address:
    try:
        recipient = Address(addr_spec=email)
        if not recipient.username or not recipient.domain:
            raise ValueError
    except (HeaderParseError, ValueError, IndexError):
        raise HTTPException(422, "Invalid invitation email address.") from None
    return recipient


def _invitation_delivery(db: Session, email: str) -> tuple[InvitationMailer, Address]:
    recipient = _invitation_recipient(email)
    try:
        return InvitationMailer.configured(db), recipient
    except (HeaderParseError, ValueError, IndexError, InvalidToken):
        raise HTTPException(503, "Invitation email is not configured.") from None


def _deliver_invitation(mailer: InvitationMailer, recipient: Address, token: str) -> _InvitationToken:
    if mailer.send(recipient, token):
        return _InvitationToken(email_status="accepted")
    return _InvitationToken(token=token, email_status="unconfirmed")


@router.patch(
    "/admin/invitations/{invitation_id}", response_model_exclude_none=True,
    openapi_extra=_json_body_schema(_InvitationEmail),
)
def change_invitation_email(
    invitation_id: UUID, db: Db, request: Request, response: Response,
    actor: Annotated[CurrentIdentity, Depends(require_permission(*_PROVISION_PERMISSIONS))],
    body: Annotated[_InvitationEmail, Depends(_invitation_email_body)],
) -> _InvitationToken:
    _authorize_write(request, db, actor, set(_PROVISION_PERMISSIONS))
    _invitation_recipient(body.email)
    invitation = db.get(UserInvitation, invitation_id)
    if invitation is None:
        raise HTTPException(404, "Invitation not found.")
    token = service.replace_invitation_email(db, actor.id, invitation, body.email)
    response.headers.update(_NO_STORE)
    return _InvitationToken(token=token)


@router.post(
    "/admin/invitations/{invitation_id}/resend", response_model_exclude_none=True,
)
def resend_invitation(
    invitation_id: UUID, db: Db, request: Request, response: Response,
    actor: Annotated[CurrentIdentity, Depends(require_permission(*_PROVISION_PERMISSIONS))],
) -> _InvitationToken:
    _authorize_write(request, db, actor, set(_PROVISION_PERMISSIONS))
    invitation = db.get(UserInvitation, invitation_id)
    if invitation is None:
        raise HTTPException(404, "Invitation not found.")
    mailer, recipient = _invitation_delivery(db, invitation.email)
    token = service.resend_invitation(db, actor.id, invitation)
    response.headers.update(_NO_STORE)
    return _deliver_invitation(mailer, recipient, token)


@router.post(
    "/admin/invitations", status_code=201, response_model_exclude_none=True,
    openapi_extra=_json_body_schema(_InvitationCreate),
)
def create_invitation(
    db: Db, request: Request, response: Response,
    actor: Annotated[CurrentIdentity, Depends(require_permission(*_PROVISION_PERMISSIONS))],
    body: Annotated[_InvitationCreate, Depends(_invitation_create_body)],
) -> _InvitationToken:
    _authorize_write(request, db, actor, set(_PROVISION_PERMISSIONS))
    delivery = _invitation_delivery(db, body.email) if body.send_email else None
    response.headers.update(_NO_STORE)
    token = service.create_invitation(
        db, actor.id, email=body.email, username=body.username, role_name=body.role,
    )
    return _deliver_invitation(*delivery, token) if delivery else _InvitationToken(token=token)


@router.post(
    "/auth/accept-invitation", status_code=204, dependencies=[Depends(require_same_origin)],
    openapi_extra=_json_body_schema(_InvitationAccept),
)
def accept_invitation(
    db: Db, body: Annotated[_InvitationAccept, Depends(_invitation_accept_body)],
) -> Response:
    service.accept_invitation(db, token=body.token, password=body.password)
    return Response(status_code=204, headers=_NO_STORE)


@router.patch("/admin/users/{user_id}")
def update_user(
    user_id: UUID, body: _UserUpdate, db: Db, request: Request, response: Response,
    actor: Annotated[CurrentIdentity, Depends(get_current_identity)],
) -> _UserSummary:
    required = set()
    if body.role is not None:
        required.add("assign_roles")
    if body.is_active is not None:
        required.add("delete_users")
    _authorize_write(request, db, actor, required)
    response.headers.update(_NO_STORE)
    return _summary(service.update_user(
        db, actor.id, user_id, is_active=body.is_active, role_name=body.role,
    ))
