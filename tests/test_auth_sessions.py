"""Session and permission integration tests using the real application and PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from threading import Barrier, Event
from uuid import UUID, uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import sessionmaker

from app.auth import dependencies
from app.auth.models import Permission, Role, User
from app.auth.passwords import hash_password, validate_new_password, verify_password
from app.auth.session_models import AuthSession, LoginThrottle
from app.auth.throttle import ACCOUNT_LIMIT, PEER_LIMIT, WINDOW_SECONDS, reserve_login
from app.main import app
from scripts.auth_seed import ROLE_PERMISSIONS, seed_admin

ORIGIN = "https://auth.example.test"
PASSWORD = "synthetic-sign-in-test"
COOKIE = "__Host-ql_session"
NOW = datetime(2026, 2, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def encoded_password():
    # Use a different cost from the application's new-password default.
    return PasswordHasher(memory_cost=19456, time_cost=2, parallelism=1).hash(PASSWORD)


@pytest.fixture
def auth_db(pg_engine, monkeypatch, encoded_password):
    session_factory = sessionmaker(bind=pg_engine, expire_on_commit=False, autoflush=False)
    domain = f"{uuid4().hex}.example.test"
    email = f"Admin@{domain}"
    seed_admin(pg_engine, email=email, username=domain, password_hash=encoded_password)

    def add_user(role_name, **values):
        with session_factory.begin() as db:
            role = db.scalar(select(Role).where(Role.name == role_name))
            user = User(
                email=f"{uuid4().hex}@{domain}", username=uuid4().hex,
                hashed_password=encoded_password, **values,
            )
            user.roles.append(role)
            db.add(user)
        return user

    import app.auth.router as auth_router

    monkeypatch.setenv("LOS_AUTH_ORIGIN", ORIGIN)
    monkeypatch.delenv("LOS_AUTH_INSECURE_LOCAL", raising=False)
    monkeypatch.setattr(auth_router, "utc_now", lambda: NOW)
    monkeypatch.setattr(dependencies, "utc_now", lambda: NOW)
    with session_factory.begin() as db:
        db.execute(delete(LoginThrottle))

    yield session_factory, email, add_user

    with session_factory.begin() as db:
        db.execute(delete(User).where(User.email.endswith("@" + domain)))
        db.execute(delete(LoginThrottle))


def _login(client, email, password=PASSWORD, headers=None):
    return client.post(
        "/api/v1/auth/login", json={"email": email, "password": password},
        headers={"Origin": ORIGIN} if headers is None else headers,
    )


def _mutation_headers(identity):
    return {"Origin": ORIGIN, "X-CSRF-Token": identity["csrf_token"]}


def test_public_surface_no_private_aliases(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "private.json").write_text('{"secret":"synthetic"}')
    monkeypatch.chdir(tmp_path)
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as client:
        for asset in ("/", "/app.js", "/styles.css", "/dashboard.js", "/loan.js"):
            assert client.get(asset).status_code == 200, asset
        for path in (
            "/private.json", "/data/private.json", "/static/private.json", "/index.html",
            "/docs", "/redoc", "/openapi.json", "/api/docs", "/api/v1/docs",
            "/api/v1/clock/", "/clock",
        ):
            assert client.get(path).status_code == 404, path
        for path in (
            "/api/v1/auth/me", "/api/v1/clock", "/api/v1/intake/borrowers",
            "/api/v1/servicing/loans", "/api/v1/documents", "/api/v1/audit",
            "/api/v1/portfolio/summary", "/api/v1/notifications?borrower_id=synthetic",
        ):
            response = client.get(path)
            assert (response.status_code, response.headers["cache-control"]) == (401, "no-store")
        assert client.post("/api/v1/clock/advance", json={"days": 1}).status_code == 401
        assert client.post("/api/v1/auth/logout").status_code == 401
        response = client.get("/api/v1/health")
        assert response.status_code == 200 and response.json()["status"] == "ok"
        assert set(response.json()) <= {"status", "db", "lending_storage"}


def test_login_rotates_and_logout_revokes_server_side(auth_db):
    session_factory, email, _ = auth_db
    with TestClient(app, base_url=ORIGIN) as client, TestClient(app, base_url=ORIGIN) as replay:
        response = _login(client, " " + email.upper() + " ")
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        cookie = response.headers["set-cookie"]
        assert cookie.startswith(COOKIE + "=")
        for flag in ("; HttpOnly", "; Secure", "; Path=/", "; SameSite=strict", "; Max-Age=28800"):
            assert flag in cookie
        assert "domain=" not in cookie.lower()
        identity = response.json()
        assert set(identity) == {"id", "email", "username", "roles", "permissions", "csrf_token"}
        assert identity["email"] == email
        assert identity["roles"] == ["admin"]
        assert identity["permissions"] == sorted(ROLE_PERMISSIONS["admin"])
        assert client.get("/api/v1/auth/me").json() == identity
        assert client.get("/api/v1/portfolio/summary").status_code == 200
        old_token = client.cookies[COOKIE]
        old_digest = sha256(old_token.encode("ascii")).hexdigest()
        with session_factory() as db:
            row = db.get(AuthSession, old_digest)
            assert row.token_hash != old_token and row.csrf_token != old_token
            assert row.csrf_token == identity["csrf_token"] and row.created_at == NOW
            assert row.expires_at == NOW + timedelta(hours=8)
            assert db.get(User, UUID(identity["id"])).last_login == NOW
        assert _login(client, email).status_code == 403
        rotated = _login(client, email, headers=_mutation_headers(identity))
        assert rotated.status_code == 200
        assert client.cookies[COOKIE] != old_token
        assert rotated.json()["csrf_token"] != identity["csrf_token"]
        replay.cookies.set(COOKIE, old_token)
        assert replay.get("/api/v1/auth/me").status_code == 401
        replay.cookies.set(COOKIE, client.cookies[COOKIE])
        assert client.post("/api/v1/auth/logout", headers=_mutation_headers(identity)).status_code == 403
        result = client.post("/api/v1/auth/logout", headers=_mutation_headers(rotated.json()))
        assert result.status_code == 204 and not result.content
        assert "Max-Age=0" in result.headers["set-cookie"]
        assert replay.get("/api/v1/auth/me").status_code == 401
    with session_factory() as db:
        assert db.scalar(select(func.count()).select_from(AuthSession)) == 0


def test_login_origin_json_size_and_generic_errors(auth_db):
    _, email, add_user = auth_db
    inactive = add_user("admin", is_active=False)
    locked = add_user("admin", is_locked=True)
    deleted = add_user("admin", is_active=False, deleted_at=NOW)
    with TestClient(app, base_url=ORIGIN) as client:
        for origin in ({}, {"Origin": "null"}, {"Origin": ORIGIN + ".evil.example"},
                       {"Origin": "http://auth.example.test"}):
            assert _login(client, email, headers=origin).status_code == 403
        assert client.post("/api/v1/auth/login", data={"email": email, "password": PASSWORD},
                           headers={"Origin": ORIGIN}).status_code == 415
        large = client.post("/api/v1/auth/login", content=iter((b"a" * 4096,) * 3),
                            headers={"Origin": ORIGIN, "Content-Type": "application/json"})
        assert large.status_code == 413
        for candidate, password in (
            (email, "wrong"), ("missing@example.test", PASSWORD), (inactive.email, PASSWORD),
            (locked.email, PASSWORD), (deleted.email, PASSWORD), (email, "x" * 257), ("bad", PASSWORD),
        ):
            response = _login(client, candidate, password)
            assert response.status_code == 401
            assert response.json() == {"detail": "Invalid email or password"}
            assert "set-cookie" not in response.headers


def test_live_roles_account_state_expiry_and_permission_recheck(auth_db):
    session_factory, _, add_user = auth_db
    viewer = add_user("viewer")
    editor = add_user("editor")
    with TestClient(app, base_url=ORIGIN) as client:
        for user in (editor, viewer):
            client.cookies.clear()
            identity_response = _login(client, user.email)
            assert identity_response.status_code == 200
            assert client.get("/api/v1/documents").status_code == 403
            assert client.post("/api/v1/clock/advance", json={"days": 0},
                               headers=_mutation_headers(identity_response.json())).status_code == 403
        identity = identity_response.json()
        token = client.cookies[COOKIE]
        scope = {
            "type": "http", "method": "PATCH",
            "headers": [(b"cookie", f"{COOKIE}={token}".encode()),
                        (b"origin", ORIGIN.encode()),
                        (b"x-csrf-token", identity["csrf_token"].encode())],
        }
        request = Request(scope)
        with session_factory() as reader:
            original = dependencies.get_current_identity(request, reader)
            assert original.roles == ["viewer"] and "read_users" in original.permissions
            with session_factory.begin() as writer:
                reader_role = writer.scalar(select(Role).where(Role.name == "viewer"))
                reader_role.is_active = False
            assert dependencies.get_current_identity(request, reader) is original
            refreshed = dependencies.load_current_identity(request, reader)
            assert refreshed.roles == [] and refreshed.permissions == []
        with session_factory.begin() as db:
            db.execute(update(Role).where(Role.name == "viewer").values(is_active=True))
            db.execute(update(Permission).where(Permission.name == "read_users").values(is_active=False))
        try:
            assert "read_users" not in client.get("/api/v1/auth/me").json()["permissions"]
        finally:
            with session_factory.begin() as db:
                db.execute(update(Permission).where(Permission.name == "read_users").values(is_active=True))
        with session_factory.begin() as db:
            db.execute(update(User).where(User.id == viewer.id).values(is_locked=True))
        assert client.get("/api/v1/auth/me").status_code == 403
        with session_factory.begin() as db:
            db.execute(update(User).where(User.id == viewer.id).values(is_locked=False))
            db.execute(update(AuthSession).where(AuthSession.user_id == viewer.id).values(
                created_at=NOW - timedelta(hours=8), expires_at=NOW,
            ))
        assert client.get("/api/v1/auth/me").status_code == 401
        with pytest.raises(HTTPException) as error, session_factory() as db:
            dependencies.load_current_identity(request, db)
        assert error.value.status_code == 401


def test_csrf_denials_do_not_advance_clock(auth_db):
    _, email, _ = auth_db
    with TestClient(app, base_url=ORIGIN) as client:
        identity = _login(client, email).json()
        before = client.get("/api/v1/clock").json()
        for headers in (
            {}, {"Origin": ORIGIN}, {"X-CSRF-Token": identity["csrf_token"]},
            {"Origin": ORIGIN, "X-CSRF-Token": "x" * 43},
            {"Origin": "https://other.example.test", "X-CSRF-Token": identity["csrf_token"]},
            list(_mutation_headers(identity).items()) + [("X-CSRF-Token", identity["csrf_token"])],
        ):
            response = client.post("/api/v1/clock/advance", json={"days": 1}, headers=headers)
            assert response.status_code == 403
            assert client.get("/api/v1/clock").json() == before
        advanced = client.post("/api/v1/clock/advance", json={"days": 0},
                               headers=_mutation_headers(identity))
        assert advanced.status_code == 200 and advanced.json()["today"] == before["today"]


def test_local_cookie_requires_explicit_loopback_mode(auth_db, monkeypatch):
    _, email, _ = auth_db
    monkeypatch.setenv("LOS_AUTH_INSECURE_LOCAL", "1")
    monkeypatch.setenv("LOS_AUTH_ORIGIN", "http://localhost:8000")
    with TestClient(app, base_url="http://elsewhere.example.test") as client:
        assert _login(client, email, headers={"Origin": "http://localhost:8000"}).status_code == 403
    with TestClient(app, base_url="http://localhost:8000") as client:
        response = _login(client, email, headers={"Origin": "http://localhost:8000"})
        assert response.status_code == 200
        assert response.headers["set-cookie"].startswith("ql_session_dev=")
        assert "; Secure" not in response.headers["set-cookie"]
        assert client.get("/api/v1/auth/me").status_code == 200


def test_throttling_across_clients_and_reset(auth_db, monkeypatch):
    _, email, _ = auth_db
    import app.auth.router as auth_router

    for i in range(ACCOUNT_LIMIT):
        with TestClient(app, base_url=ORIGIN, client=(f"192.0.2.{i + 1}", 4000)) as client:
            assert _login(client, email.upper(), "wrong").status_code == 401
    with TestClient(app, base_url=ORIGIN, client=("192.0.2.50", 4000)) as client:
        blocked = _login(client, email)
        assert blocked.status_code == 429 and blocked.headers["retry-after"] == str(WINDOW_SECONDS)
        monkeypatch.setattr(auth_router, "utc_now", lambda: NOW + timedelta(seconds=WINDOW_SECONDS))
        assert _login(client, email).status_code == 200


def test_concurrent_throttle_and_peer_budget(auth_db):
    session_factory, email, _ = auth_db
    peers = ACCOUNT_LIMIT * 2
    start = Barrier(peers)

    def reserve_account(index):
        start.wait(timeout=5)
        with session_factory() as db:
            return reserve_login(db, email.upper(), f"198.51.100.{index + 1}", NOW)

    with ThreadPoolExecutor(max_workers=peers) as executor:
        results = list(executor.map(reserve_account, range(peers)))
    assert results.count(None) == ACCOUNT_LIMIT
    assert results.count(WINDOW_SECONDS) == peers - ACCOUNT_LIMIT
    with session_factory() as db:
        for n in range(PEER_LIMIT):
            assert reserve_login(db, f"unique-{n}@example.test", "2001:db8::1", NOW) is None
        assert reserve_login(db, "another@example.test", "2001:db8::2", NOW) == WINDOW_SECONDS
        assert reserve_login(db, "another@example.test", "2001:db8:0:1::1", NOW) is None


def test_deactivation_committed_during_password_verify_prevents_session(auth_db, monkeypatch):
    session_factory, _, add_user = auth_db
    user = add_user("admin")
    verified, release = Event(), Event()
    import app.auth.router as auth_router

    def pause_after_verify(encoded, password):
        ok = verify_password(encoded, password)
        verified.set()
        assert release.wait(timeout=5)
        return ok

    monkeypatch.setattr(auth_router, "verify_password", pause_after_verify)

    def sign_in():
        with TestClient(app, base_url=ORIGIN) as client:
            return _login(client, user.email)

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(sign_in)
        try:
            assert verified.wait(timeout=5)
            with session_factory.begin() as db:
                target = db.scalar(select(User).where(User.id == user.id).with_for_update())
                target.is_active = False
                dependencies.revoke_user_sessions(db, user.id)
        finally:
            release.set()
        assert future.result(timeout=5).status_code == 401
    with session_factory() as db:
        assert db.scalar(select(AuthSession).where(AuthSession.user_id == user.id)) is None


def test_password_helpers_bounds_and_argon2id():
    for password in ("a" * 11, "a" * 257, "\ud800" * 12):
        with pytest.raises(ValueError):
            validate_new_password(password)
    password = "🔑" * 256
    assert validate_new_password(password) == password
    encoded = hash_password(password)
    assert encoded.startswith("$argon2id$v=19$m=65536,t=3,p=1$")
    assert verify_password(encoded, password)
    assert not verify_password(encoded.replace("m=65536", "m=999999"), password)
