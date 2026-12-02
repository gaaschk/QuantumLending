"""Same-origin user management and staff invitation endpoints."""

import json
import re
from typing import Annotated, TypeVar
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError, field_validator, model_validator
from sqlalchemy.orm import Session

from app.auth import admin_service as service
from app.auth.dependencies import (
    CurrentIdentity, get_current_identity, load_current_identity, require_permission,
    require_same_origin,
)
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
    token: str


class _InvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: str = Field(min_length=1, max_length=255)
    username: str = Field(min_length=1, max_length=150)
    role: service.BuiltinRole

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        value = value.lower()
        if len(value) > 255 or not value.isprintable() or not re.fullmatch(r"[^@\s]+@[^@\s]+", value):
            raise ValueError("Invalid email")
        return value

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


@router.post(
    "/admin/invitations", status_code=201,
    openapi_extra=_json_body_schema(_InvitationCreate),
)
def create_invitation(
    db: Db, request: Request, response: Response,
    actor: Annotated[CurrentIdentity, Depends(require_permission(*_PROVISION_PERMISSIONS))],
    body: Annotated[_InvitationCreate, Depends(_invitation_create_body)],
) -> _InvitationToken:
    _authorize_write(request, db, actor, set(_PROVISION_PERMISSIONS))
    response.headers.update(_NO_STORE)
    return _InvitationToken(token=service.create_invitation(
        db, actor.id, email=body.email, username=body.username, role_name=body.role,
    ))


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
