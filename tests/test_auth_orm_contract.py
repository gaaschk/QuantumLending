"""RBAC model tests on an isolated database with foreign keys enforced."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, delete, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.models import Permission, Role, RolePermission, User, UserRole
from app.db import Base


@pytest.fixture
def session():
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection, _):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    try:
        Base.metadata.create_all(engine)
        with Session(engine, autoflush=False) as db:
            yield db
    finally:
        engine.dispose()


def make_graph(session):
    user = User(email=" user@example.test ", username="viewer", hashed_password="test-hash")
    role = Role(name="viewer")
    permission = Permission(name="applications:read")
    user.roles.append(role)
    permission.roles.append(role)
    session.add_all([user, permission])
    session.commit()
    return user, role, permission


def test_round_trip_bidirectional_relationships_and_defaults(session):
    user, role, permission = make_graph(session)
    session.expire_all()

    assert user.roles == [role]
    assert role.users == [user]
    assert role.permissions == [permission]
    assert permission.roles == [role]
    assert user.user_roles[0].role is role
    assert permission.role_permissions[0].role is role
    assert user.username == "viewer"
    assert user.email == "user@example.test"
    assert user.is_active is True
    assert user.is_locked is False
    assert user.deleted_at is None
    assert role.is_active is True
    assert permission.is_active is True
    for row in (user, role, permission, user.user_roles[0], role.role_permissions[0]):
        assert isinstance(row.id, UUID)
    for row in (user, role, permission):
        assert row.created_at is not None
        assert row.updated_at is not None
    assert user.user_roles[0].assigned_at is not None
    assert role.role_permissions[0].assigned_at is not None


def test_updated_at_changes_on_orm_update(session):
    user = User(
        email="user@example.test", username="viewer", hashed_password="test-hash",
        updated_at=datetime(2000, 1, 1, tzinfo=timezone.utc),
    )
    session.add(user)
    session.commit()
    old_created_at, old_updated_at = user.created_at, user.updated_at

    user.is_locked = True
    session.commit()

    assert user.created_at == old_created_at
    assert user.updated_at > old_updated_at


def test_unique_email_is_case_insensitive(session):
    make_graph(session)
    with pytest.raises(IntegrityError), session.begin_nested():
        session.add(User(email="USER@example.test", username="different", hashed_password="test-hash"))
        session.flush()


@pytest.mark.parametrize(
    ("model", "values"),
    [
        (User, {"email": "different@example.test", "username": "viewer", "hashed_password": "test-hash"}),
        (Role, {"name": "viewer"}),
        (Permission, {"name": "applications:read"}),
    ],
)
def test_duplicate_identity_names_are_rejected(session, model, values):
    make_graph(session)
    with pytest.raises(IntegrityError), session.begin_nested():
        session.add(model(**values))
        session.flush()


def test_soft_delete_requires_inactive_user(session):
    user, role, _ = make_graph(session)
    with pytest.raises(IntegrityError), session.begin_nested():
        user.deleted_at = datetime.now(timezone.utc)
        session.flush()

    user.deleted_at = datetime.now(timezone.utc)
    user.is_active = False
    session.commit()
    assert user.deleted_at is not None
    assert user.roles == [role]


def test_audit_links_set_null_on_hard_delete(session):
    user, role, permission = make_graph(session)
    other = User(email="other@example.test", username="other", hashed_password="test-hash")
    other.created_by = role.created_by = permission.updated_by = user
    session.add(other)
    session.commit()

    session.execute(delete(User).where(User.id == user.id))
    session.commit()
    assert other.created_by is None
    assert role.created_by is None
    assert permission.updated_by is None


@pytest.mark.parametrize("model", [UserRole, RolePermission])
def test_database_rejects_duplicate_memberships(session, model):
    user, role, permission = make_graph(session)
    columns = (
        {"user_id": user.id, "role_id": role.id}
        if model is UserRole
        else {"role_id": role.id, "permission_id": permission.id}
    )
    with pytest.raises(IntegrityError), session.begin_nested():
        session.execute(model.__table__.insert().values(**columns))


def test_database_rejects_grants_to_missing_parents(session):
    user, _, _ = make_graph(session)
    with pytest.raises(IntegrityError), session.begin_nested():
        session.add(UserRole(user_id=user.id, role_id=uuid4()))
        session.flush()


@pytest.mark.parametrize(
    ("model", "remaining_user_roles", "remaining_role_permissions"),
    [(User, 0, 1), (Role, 0, 0), (Permission, 1, 0)],
)
def test_database_cascades_only_associations(
    session, model, remaining_user_roles, remaining_role_permissions
):
    user, role, permission = make_graph(session)
    deleted_id = {User: user.id, Role: role.id, Permission: permission.id}[model]
    session.execute(delete(model).where(model.id == deleted_id))
    session.commit()
    assert session.scalar(select(func.count()).select_from(UserRole)) == remaining_user_roles
    assert (
        session.scalar(select(func.count()).select_from(RolePermission))
        == remaining_role_permissions
    )
    for parent in (User, Role, Permission):
        assert session.scalar(select(func.count()).select_from(parent)) == (parent is not model)


def test_removing_associations_does_not_delete_parents(session):
    user, role, permission = make_graph(session)
    role.users.remove(user)
    role.permissions.remove(permission)
    session.commit()
    assert user.roles == []
    assert permission.roles == []
    assert session.get(Role, role.id) is role
