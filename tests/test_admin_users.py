"""End-to-end account management against disposable PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from threading import Barrier, Event
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text, update
from sqlalchemy.orm import sessionmaker

from app.auth import admin_service
from app.auth.admin_models import UserAdminAudit, UserInvitation
from app.auth.dependencies import utc_now
from app.auth.models import Permission, Role, User
from app.auth.passwords import hash_password, verify_password
from app.auth.session_models import AuthSession
from app.db import get_db
from app.main import app
from scripts.auth_seed import seed_admin

_ORIGIN = "https://lending.example.test"
_PASSWORD = "independent test-only passphrase"
_USERS = "/api/v1/admin/users"
_INVITE = "/api/v1/admin/invitations"
_ACCEPT = "/api/v1/auth/accept-invitation"
_ME = "/api/v1/auth/me"


@pytest.fixture(scope="module")
def password_hash():
    return hash_password(_PASSWORD)


@pytest.fixture
def db_sessions(pg_engine, monkeypatch, password_hash):
    schema = "admin_" + uuid4().hex
    with pg_engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    url = pg_engine.url.update_query_dict({"options": f"-csearch_path={schema}"})
    engine = create_engine(url, pool_size=8)
    sessions = sessionmaker(engine, expire_on_commit=False, autoflush=False)

    def use_test_db():
        with sessions() as db:
            yield db

    monkeypatch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
    monkeypatch.setenv("LOS_AUTH_ORIGIN", _ORIGIN)
    monkeypatch.delenv("LOS_AUTH_INSECURE_LOCAL", raising=False)
    monkeypatch.setitem(app.dependency_overrides, get_db, use_test_db)
    try:
        root = Path(__file__).resolve().parents[1]
        cfg = Config(str(root / "alembic.ini"))
        cfg.set_main_option("script_location", str(root / "alembic"))
        command.upgrade(cfg, "head")
        seed_admin(engine, email="admin@example.test", username="admin", password_hash=password_hash)
        yield sessions
    finally:
        engine.dispose()
        with pg_engine.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))


def _client() -> TestClient:
    return TestClient(app, base_url=_ORIGIN)


def _login(username: str) -> TestClient:
    client = _client()
    res = client.post(
        "/api/v1/auth/login", headers={"Origin": _ORIGIN},
        json={"email": f"{username}@example.test", "password": _PASSWORD},
    )
    assert res.status_code == 200
    client.headers.update({"Origin": _ORIGIN, "X-CSRF-Token": res.json()["csrf_token"]})
    return client


def _user(sessions, username, password_hash, role, **fields):
    with sessions.begin() as db:
        user = User(
            email=f"{username}@example.test", username=username, hashed_password=password_hash,
            **fields,
        )
        user.roles.append(db.scalar(select(Role).where(Role.name == role)))
        db.add(user)
        db.flush()
        return user.id


def _delegate(sessions, permissions):
    with sessions.begin() as db:
        role = Role(name="delegate")
        role.permissions.extend(db.scalars(select(Permission).where(Permission.name.in_(permissions))))
        db.add(role)


def _invite(client, *, username="staff", role="viewer", email=None):
    return client.post(_INVITE, json={
        "username": username, "email": email or f"{username}@example.test", "role": role,
    })


def _accept(token, *, origin=_ORIGIN, password=_PASSWORD):
    return _client().post(_ACCEPT, headers={"Origin": origin}, json={"token": token, "password": password})


def test_invitation_provisions_only_on_redemption_and_audits(db_sessions):
    admin = _login("admin")
    actor = admin.get(_ME).json()["id"]
    res = _invite(admin, email=" STAFF@EXAMPLE.TEST ")
    assert res.status_code == 201 and res.headers["cache-control"] == "no-store"
    token = res.json()["token"]
    assert len(token) == 43 and set(res.json()) == {"token"}
    with db_sessions() as db:
        invitation = db.scalar(select(UserInvitation))
        assert invitation.token_hash == sha256(token.encode()).hexdigest()
        assert invitation.expires_at - invitation.created_at == timedelta(hours=24)
        assert db.get(User, invitation.id) is None
        assert db.scalar(select(func.count()).select_from(UserAdminAudit)) == 1
        invitation_id = invitation.id

    assert _accept(token, origin="https://other.example.test").status_code == 403
    assert _accept(token, password="shortsecret").status_code == 422
    assert _accept(token).status_code == 204
    assert _accept(token).status_code == 400
    staff = _login("staff")
    assert staff.get(_ME).json()["roles"] == ["viewer"]
    assert staff.get(_USERS).json()["users"][1] == {
        "id": str(invitation_id), "email": "staff@example.test", "username": "staff",
        "is_active": True, "roles": ["viewer"],
    }
    with db_sessions() as db:
        user = db.get(User, invitation_id)
        assert user.hashed_password != _PASSWORD and verify_password(user.hashed_password, _PASSWORD)
        assert db.get(UserInvitation, invitation_id).consumed_at is not None
        entries = db.scalars(select(UserAdminAudit)).all()
        assert {(row.action, str(row.actor_id), row.target_id, row.role) for row in entries} == {
            ("invitation_created", actor, invitation_id, "viewer"),
            ("invitation_accepted", str(invitation_id), invitation_id, "viewer"),
        }


def test_invitation_expiry_reissue_and_private_validation(db_sessions):
    admin = _login("admin")
    first = _invite(admin).json()["token"]
    assert _invite(admin, username="different", email="staff@example.test").status_code == 409
    second = _invite(admin).json()["token"]
    assert second != first
    assert _accept(first).status_code == 400
    with db_sessions.begin() as db:
        now = utc_now()
        db.execute(update(UserInvitation).where(UserInvitation.revoked_at.is_(None)).values(
            created_at=now - timedelta(days=2), expires_at=now - timedelta(days=1)
        ))
    expired = _accept(second)
    assert expired.status_code == 400 and expired.json() == _accept("A" * 43).json()
    assert "drop-me" not in _accept(second, password="drop-me").text
    malformed = _client().post(_ACCEPT, headers={
        "Origin": _ORIGIN, "Content-Type": "application/json",
    }, content=b'{"password":"hidden-test-input",')
    assert malformed.status_code == 422 and "hidden-test-input" not in malformed.text
    assert _invite(admin, email="ADMIN@EXAMPLE.TEST").status_code == 409
    assert _invite(admin, role="custom").status_code == 422


@pytest.mark.parametrize("permission", ["read_users", "write_users", "assign_roles", "delete_users"])
def test_permissions_are_independent_and_patch_checks_every_field(db_sessions, password_hash, permission):
    _delegate(db_sessions, [permission])
    _user(db_sessions, "staff", password_hash, "delegate")
    user_id = _user(db_sessions, "target", password_hash, "viewer")
    anonymous = _client()
    assert anonymous.get(_USERS).status_code == 401
    assert _invite(anonymous).status_code == 401
    staff = _login("staff")
    assert staff.get(_USERS).status_code == (200 if permission == "read_users" else 403)
    assert _invite(staff).status_code == 403  # The same actor must have both grants.
    url = f"{_USERS}/{user_id}"
    assert staff.patch(url, json={"role": "editor", "is_active": False}).status_code == 403
    status = staff.patch(url, json={"is_active": False})
    assert status.status_code == (200 if permission == "delete_users" else 403)
    role = staff.patch(url, json={"role": "editor"})
    assert role.status_code == (200 if permission == "assign_roles" else 403)
    with db_sessions() as db:
        actions = set(db.scalars(select(UserAdminAudit.action)))
        assert actions == {
            "assign_roles": {"role_changed"}, "delete_users": {"user_deactivated"},
        }.get(permission, set())


def test_patch_revokes_every_session_and_cannot_restore_a_revoked_invite(db_sessions, password_hash):
    target_id = _user(db_sessions, "target", password_hash, "admin")
    target = _login("target")
    second_session = _login("target")
    pending = _invite(target).json()["token"]
    admin = _login("admin")
    actor = admin.get(_ME).json()["id"]
    url = f"{_USERS}/{target_id}"
    res = admin.patch(url, json={"role": "editor"}, headers={"X-CSRF-Token": "A" * 43})
    assert res.status_code == 403
    for fields in ({}, {"role": None}, {"role": "custom"}, {"is_active": "false"}):
        assert admin.patch(url, json=fields).status_code == 422
    res = admin.patch(url, json={"role": "editor"})
    assert res.status_code == 200 and res.json()["roles"] == ["editor"]
    assert target.get(_ME).status_code == second_session.get(_ME).status_code == 401
    with db_sessions() as db:
        assert db.scalar(select(func.count()).select_from(AuthSession).where(
            AuthSession.user_id == target_id
        )) == 0
    reauth = _login("target")
    assert admin.patch(url, json={"is_active": False}).json()["is_active"] is False
    assert reauth.get(_ME).status_code == 401
    assert admin.patch(url, json={"is_active": True, "role": "admin"}).status_code == 200
    assert _accept(pending).status_code == 400
    assert _login("target").get(_ME).json()["roles"] == ["admin"]
    with db_sessions() as db:
        audit = db.scalars(select(UserAdminAudit).where(UserAdminAudit.target_id == target_id)).all()
        assert len(audit) == 4 and {str(row.actor_id) for row in audit} == {actor}
        assert {(row.action, row.role, row.is_active) for row in audit} == {
            ("role_changed", "editor", None), ("role_changed", "admin", None),
            ("user_deactivated", None, False), ("user_reactivated", None, True),
        }


def test_last_admin_excludes_unusable_accounts_and_self_edits(db_sessions, password_hash):
    _delegate(db_sessions, ["delete_users", "assign_roles"])
    _user(db_sessions, "delegate", password_hash, "delegate")
    _user(db_sessions, "locked", password_hash, "admin", is_locked=True)
    _user(db_sessions, "inactive", password_hash, "admin", is_active=False)
    deleted = _user(db_sessions, "deleted", password_hash, "admin", is_active=False, deleted_at=utc_now())
    admin = _login("admin")
    operator = _login("delegate")
    url = f"{_USERS}/{admin.get(_ME).json()['id']}"
    assert admin.patch(url, json={"is_active": False}).status_code == 403
    assert admin.patch(url, json={"role": "viewer"}).status_code == 403
    assert operator.patch(url, json={"is_active": False}).status_code == 409
    assert operator.patch(url, json={"role": "viewer"}).status_code == 409
    assert admin.patch(f"{_USERS}/{deleted}", json={"is_active": True}).status_code == 404
    with db_sessions.begin() as db:
        db.execute(update(Role).where(Role.name == "editor").values(is_active=False))
    assert _invite(admin, role="editor").status_code == 400
    assert admin.patch(f"{_USERS}/{deleted}", json={"role": "viewer"}).status_code == 404


def test_role_update_keeps_existing_selected_membership(db_sessions, password_hash):
    user_id = _user(db_sessions, "staff", password_hash, "viewer")
    with db_sessions.begin() as db:
        staff = db.get(User, user_id)
        existing = staff.user_roles[0].id
        staff.roles.append(db.scalar(select(Role).where(Role.name == "admin")))
    admin, staff_client = _login("admin"), _login("staff")
    response = admin.patch(f"{_USERS}/{user_id}", json={"role": "viewer"})
    assert response.status_code == 200 and response.json()["roles"] == ["viewer"]
    assert staff_client.get(_ME).status_code == 401
    with db_sessions() as db:
        assert [grant.id for grant in db.get(User, user_id).user_roles] == [existing]


def test_concurrent_last_admin_removals_allow_only_one(db_sessions, password_hash):
    _delegate(db_sessions, ["delete_users", "assign_roles"])
    _user(db_sessions, "delegate", password_hash, "delegate")
    other_id = _user(db_sessions, "other", password_hash, "admin")
    first_id = _login("admin").get(_ME).json()["id"]
    barrier = Barrier(2)

    def change(user_id, payload):
        operator = _login("delegate")
        barrier.wait(timeout=10)
        return operator.patch(f"{_USERS}/{user_id}", json=payload).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        deactivate = pool.submit(change, first_id, {"is_active": False})
        demote = pool.submit(change, other_id, {"role": "viewer"})
        assert sorted([deactivate.result(timeout=15), demote.result(timeout=15)]) == [200, 409]
    with db_sessions() as db:
        assert db.scalar(select(func.count()).select_from(User).where(
            User.is_active.is_(True), User.roles.any(Role.name == "admin")
        )) == 1


def test_waiting_writer_cannot_use_cached_identity_after_revocation(db_sessions, password_hash, monkeypatch):
    second_id = _user(db_sessions, "second", password_hash, "admin")
    target_id = _user(db_sessions, "target", password_hash, "viewer")
    first, second = _login("admin"), _login("second")
    first_locked, second_authorized = Event(), Event()
    real_lock = admin_service.lock_admin_writes

    def synchronize(db):
        if not first_locked.is_set():
            real_lock(db)
            first_locked.set()
            assert second_authorized.wait(timeout=10)
        else:
            second_authorized.set()  # The second writer has already passed initial auth.
            real_lock(db)

    monkeypatch.setattr(admin_service, "lock_admin_writes", synchronize)
    with ThreadPoolExecutor(max_workers=2) as pool:
        revoke = pool.submit(first.patch, f"{_USERS}/{second_id}", json={"is_active": False})
        assert first_locked.wait(timeout=10)
        stale = pool.submit(second.patch, f"{_USERS}/{target_id}", json={"role": "admin"})
        assert revoke.result(timeout=15).status_code == 200
        assert stale.result(timeout=15).status_code == 401
    with db_sessions() as db:
        assert [role.name for role in db.get(User, target_id).roles] == ["viewer"]
        assert list(db.scalars(select(UserAdminAudit.action))) == ["user_deactivated"]


def test_concurrent_redemption_is_one_use(db_sessions):
    token = _invite(_login("admin")).json()["token"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: _accept(token).status_code, range(2)))
    assert sorted(statuses) == [204, 400]
    with db_sessions() as db:
        assert db.scalar(select(func.count()).select_from(User).where(User.username == "staff")) == 1
        assert db.scalar(select(func.count()).select_from(UserAdminAudit).where(
            UserAdminAudit.action == "invitation_accepted"
        )) == 1


def test_deactivation_wins_over_login_with_prior_valid_credentials(db_sessions, password_hash, monkeypatch):
    from app.auth import router as auth_router

    user_id = _user(db_sessions, "staff", password_hash, "viewer")
    admin = _login("admin")
    verified, resume_login = Event(), Event()
    real_verify = auth_router.verify_password

    def synchronize(*args):
        result = real_verify(*args)
        assert result
        verified.set()
        assert resume_login.wait(timeout=10)
        return result

    def login():
        return _client().post(
            "/api/v1/auth/login", headers={"Origin": _ORIGIN},
            json={"email": "staff@example.test", "password": _PASSWORD},
        )

    monkeypatch.setattr(auth_router, "verify_password", synchronize)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(login)
        try:
            assert verified.wait(timeout=10)
            assert admin.patch(f"{_USERS}/{user_id}", json={"is_active": False}).status_code == 200
        finally:
            resume_login.set()
        assert result.result(timeout=10).status_code == 401
    with db_sessions() as db:
        assert db.scalar(select(func.count()).select_from(AuthSession).where(
            AuthSession.user_id == user_id
        )) == 0


def test_admin_smtp_settings_and_delivery(db_sessions, monkeypatch, password_hash):
    from cryptography.fernet import Fernet
    from app.auth.invitation_mail import InvitationMailer, InvitationSMTPSettings

    route = "/api/v1/admin/invitation-smtp"
    key = Fernet.generate_key()
    monkeypatch.setenv("LOS_INVITE_SETTINGS_KEY", key.decode())
    monkeypatch.setenv("LOS_INVITE_SMTP_ALLOWED_RELAYS", "smtp.example.test:465,smtp2.example.test:465")
    payload = {"host": "smtp.example.test", "port": 465, "username": "test-username",
               "sender": "sender@example.test", "password": "test-private-relay-password"}
    password = payload["password"]
    admin = _login("admin")
    _user(db_sessions, "viewer", password_hash, "viewer")
    viewer = _login("viewer")
    assert _client().get(route).status_code == 401
    assert viewer.get(route).status_code == 403
    assert viewer.put(route, json=payload).status_code == 403
    assert _client().put(route, cookies=admin.cookies, json=payload).status_code == 403
    assert admin.put(route, json={**payload, "host": "localhost"}).status_code == 422
    assert admin.put(route, json={**payload, "port": 587}).status_code == 422
    invalid = admin.put(route, json={**payload, "extra": password})
    assert invalid.status_code == 422 and password not in invalid.text

    for env_name, field in (("HOST", "host"), ("PORT", "port"), ("USERNAME", "username"),
                            ("PASSWORD", "password"), ("FROM", "sender")):
        monkeypatch.setenv(f"LOS_INVITE_SMTP_{env_name}", str(payload[field]))
    invite = {"email": "invited@example.test", "username": "invited", "role": "viewer", "send_email": True}
    assert admin.get(route).json()["email_enabled"] is False
    assert admin.post(_INVITE, json=invite).status_code == 503
    manual = _invite(admin, username="manual", email="manual@example.test")
    assert manual.status_code == 201 and manual.json()["token"]

    for field in ("username", "password"):
        assert admin.put(route, json={**payload, field: "café"}).status_code == 422

    saved = admin.put(route, json=payload)
    assert saved.json()["email_enabled"] is True
    assert saved.status_code == 200 and saved.headers["cache-control"] == "no-store"
    settings = admin.get(route).json()
    assert settings["email_enabled"] and settings["has_password"] and settings["host"] == "smtp.example.test"
    assert "password" not in settings and password not in saved.text
    with db_sessions() as db:
        encrypted = db.get(InvitationSMTPSettings, 1).password_ciphertext
        assert encrypted != password and Fernet(key).decrypt(encrypted.encode()).decode() == password

    without_password = {k: v for k, v in payload.items() if k != "password"}
    assert admin.put(route, json={**without_password, "host": "smtp2.example.test"}).status_code == 422
    assert admin.put(route, json={**without_password, "username": "someone-else"}).status_code == 422
    assert admin.put(route, json={**without_password, "sender": "new@example.test"}).status_code == 200

    sent = []
    def fake_send(self, recipient, token):
        assert self.password == password
        assert self.sender.addr_spec == "new@example.test"
        sent.append(token)
        return recipient.username == "invited"

    monkeypatch.setattr(InvitationMailer, "send", fake_send)
    with monkeypatch.context() as wrong_key:
        wrong_key.setenv("LOS_INVITE_SETTINGS_KEY", Fernet.generate_key().decode())
        assert admin.get(route).json()["email_enabled"] is False
        assert admin.post(_INVITE, json=invite).status_code == 503
    delivered = admin.post(_INVITE, json=invite)
    assert delivered.status_code == 201 and delivered.json() == {"email_status": "accepted"}
    assert _accept(sent[0]).status_code == 204
    uncertain = admin.post(_INVITE, json={**invite, "email": "other@example.test", "username": "other"})
    assert uncertain.json() == {"token": sent[1], "email_status": "unconfirmed"}
    monkeypatch.setenv("LOS_INVITE_SMTP_ALLOWED_RELAYS", "smtp2.example.test:465")
    assert admin.get(route).json()["email_enabled"] is False
    unavailable = admin.post(_INVITE, json={**invite, "email": "blocked@example.test", "username": "blocked"})
    assert unavailable.status_code == 503
    assert len(sent) == 2


def test_invitation_history_and_resend(db_sessions, monkeypatch, password_hash):
    from types import SimpleNamespace
    from app.auth.invitation_mail import InvitationMailer

    admin = _login("admin")
    _user(db_sessions, "viewer", password_hash, "viewer")
    viewer = _login("viewer")
    assert _client().get(_INVITE).status_code == 401
    assert viewer.get(_INVITE).status_code == 403
    assert admin.get(_INVITE).json() == {"invitations": [], "has_more": False}

    retired_token = _invite(admin, username="retired").json()["token"]
    live_replacement = _invite(admin, username="retired").json()["token"]
    assert _accept(retired_token).status_code == 400
    assert _accept(live_replacement).status_code == 204
    original = _invite(admin, username="pending", role="editor").json()["token"]
    expired_token = _invite(admin, username="expired").json()["token"]
    with db_sessions.begin() as db:
        db.execute(update(UserInvitation).where(UserInvitation.username == "expired").values(
            created_at=utc_now() - timedelta(days=2),
            expires_at=utc_now() - timedelta(days=1),
        ))

    listing = admin.get(_INVITE)
    assert listing.headers["cache-control"] == "no-store"
    records = listing.json()["invitations"]
    assert len(records) == 4
    assert original not in listing.text and sha256(original.encode()).hexdigest() not in listing.text
    assert {item["status"] for item in records} == {"pending", "accepted", "expired", "revoked"}
    assert set(records[0]) == {"id", "email", "username", "role", "created_at", "expires_at", "status"}
    page = admin.get(_INVITE, params={"limit": 1}).json()
    assert page["invitations"] == records[:1] and page["has_more"]
    assert admin.get(_INVITE, params={"offset": 1, "limit": 1}).json()["invitations"] == records[1:2]

    def route(status):
        return _INVITE + "/" + next(row["id"] for row in records if row["status"] == status) + "/resend"

    assert viewer.post(route("pending")).status_code == 403
    assert _client().post(route("pending"), cookies=admin.cookies, headers={"Origin": _ORIGIN}).status_code == 403
    assert admin.post(route("pending")).status_code == 503
    with db_sessions() as db:
        current_hash = db.scalar(select(UserInvitation.token_hash).where(UserInvitation.username == "pending"))
        assert current_hash == sha256(original.encode()).hexdigest()

    sent = []
    def fake_send(recipient, token):
        sent.append((recipient.addr_spec, token))
        return recipient.username == "pending"

    monkeypatch.setattr(InvitationMailer, "configured", classmethod(lambda cls, db: SimpleNamespace(send=fake_send)))
    assert admin.post(route("accepted")).status_code == 409
    assert admin.post(route("revoked")).status_code == 409

    response = admin.post(route("pending"))
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"email_status": "accepted"}
    assert sent[0][0] == "pending@example.test"
    assert admin.post(route("pending")).status_code == 429
    assert _accept(original).status_code == 400
    assert _accept(sent[0][1]).status_code == 204
    assert _login("pending").get(_ME).json()["roles"] == ["editor"]

    renewed = admin.post(route("expired"))
    assert renewed.json() == {"token": sent[1][1], "email_status": "unconfirmed"}
    assert sent[1][0] == "expired@example.test"
    assert _accept(expired_token).status_code == 400
    assert _accept(renewed.json()["token"]).status_code == 204
    with db_sessions() as db:
        assert db.scalar(select(func.count()).select_from(UserAdminAudit).where(
            UserAdminAudit.action == "invitation_resent"
        )) == 2


def test_pending_invitation_email_correction_revokes_old_token_without_sending(
    db_sessions, monkeypatch, password_hash,
):
    from types import SimpleNamespace
    from app.auth.invitation_mail import InvitationMailer

    sent = []
    def fake_send(recipient, token):
        sent.append((recipient.addr_spec, token))
        return True

    monkeypatch.setattr(InvitationMailer, "configured", classmethod(lambda cls, db: SimpleNamespace(send=fake_send)))
    admin = _login("admin")
    _user(db_sessions, "viewer", password_hash, "viewer")
    viewer = _login("viewer")
    original = _invite(admin, username="staff", role="editor", email="typo@example.test").json()["token"]
    _invite(admin, username="other")
    old_row = next(row for row in admin.get(_INVITE).json()["invitations"] if row["username"] == "staff")
    route = f'{_INVITE}/{old_row["id"]}'
    body = {"email": " Corrected@Example.Test "}

    assert _client().patch(route, json=body).status_code == 401
    assert viewer.patch(route, json=body).status_code == 403
    assert _client().patch(route, json=body, cookies=admin.cookies, headers={"Origin": _ORIGIN}).status_code == 403
    for email, status in (("ADMIN@example.test", 409), ("other@example.test", 409),
                          ("typo@example.test", 422), ("invalid", 422)):
        rejected = admin.patch(route, json={"email": email})
        assert rejected.status_code == status
    with db_sessions() as db:
        assert db.get(UserInvitation, UUID(old_row["id"])).token_hash == sha256(original.encode()).hexdigest()

    response = admin.patch(route, json=body)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    replacement_token = response.json()["token"]
    assert replacement_token != original and not sent
    assert admin.patch(route, json={"email": "stale@example.test"}).status_code == 409
    assert admin.post(route + "/resend").status_code == 409
    assert not sent
    assert _accept(original).status_code == 400
    rows = [row for row in admin.get(_INVITE).json()["invitations"] if row["username"] == "staff"]
    assert [(row["email"], row["status"], row["role"]) for row in rows] == [
        ("corrected@example.test", "pending", "editor"),
        ("typo@example.test", "revoked", "editor"),
    ]
    assert replacement_token not in str(rows)
    new_route = f'{_INVITE}/{rows[0]["id"]}'

    # The ordinary resend action targets only the new row, and invalidates its manual token.
    assert admin.post(new_route + "/resend").json() == {"email_status": "accepted"}
    assert len(sent) == 1 and sent[0][0] == "corrected@example.test"
    assert _accept(replacement_token).status_code == 400
    assert _accept(sent[0][1]).status_code == 204
    assert admin.patch(new_route, json={"email": "next@example.test"}).status_code == 409
    user = next(row for row in admin.get(_USERS).json()["users"] if row["username"] == "staff")
    assert user["email"] == "corrected@example.test" and user["roles"] == ["editor"]
    with db_sessions() as db:
        audit = db.scalar(select(UserAdminAudit).where(
            UserAdminAudit.action == "invitation_email_changed"
        ))
        assert str(audit.target_id) == rows[0]["id"]
        assert audit.role == "editor"


def test_cannot_edit_expired_invitation(db_sessions):
    admin = _login("admin")
    _invite(admin)
    row = admin.get(_INVITE).json()["invitations"][0]
    with db_sessions.begin() as db:
        db.execute(update(UserInvitation).values(
            created_at=utc_now() - timedelta(days=2),
            expires_at=utc_now() - timedelta(days=1),
        ))
    assert admin.patch(f'{_INVITE}/{row["id"]}', json={"email": "new@example.test"}).status_code == 409
