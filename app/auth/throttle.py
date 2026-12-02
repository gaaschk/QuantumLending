"""Atomic PostgreSQL-backed login attempt reservations."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from ipaddress import IPv6Address, ip_address, ip_network

from sqlalchemy import String, case, cast, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.auth.session_models import LoginThrottle

WINDOW_SECONDS = 300
ACCOUNT_LIMIT = 5
PEER_LIMIT = 30


def _peer_bucket(peer: str) -> str:
    try:
        ip = ip_address(peer)
    except ValueError:
        return "unknown"
    if isinstance(ip, IPv6Address):
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ip_network((ip, 64), strict=False))
    return str(ip)


def _reserve(db: Session, key: str, window: datetime, limit: int) -> bool:
    throttle = LoginThrottle.__table__
    new_window = throttle.c.window_start < window
    statement = (
        insert(throttle).values(key=sha256(key.encode("utf-8")).hexdigest(),
                                window_start=window, attempts=1)
        .on_conflict_do_update(
            index_elements=[throttle.c.key],
            set_={
                "window_start": window,
                "attempts": case((new_window, 1), else_=throttle.c.attempts + 1),
            },
            where=or_(new_window, (throttle.c.window_start == window) & (throttle.c.attempts < limit)),
        )
        .returning(throttle.c.attempts)
    )
    return db.scalar(statement) is not None


def reserve_login(db: Session, email: str, peer: str, now: datetime) -> int | None:
    """Commit each reservation before verification. Return seconds to retry if denied."""
    epoch = int(now.timestamp())
    start = epoch - epoch % WINDOW_SECONDS
    window = datetime.fromtimestamp(start, tz=timezone.utc)
    # Use the same lower() operation as the unique account index and login query.
    normalized_email = db.scalar(select(func.lower(cast(email, String))))
    allowed = (
        _reserve(db, f"peer:{_peer_bucket(peer)}", window, PEER_LIMIT)
        and _reserve(db, f"account:{normalized_email}", window, ACCOUNT_LIMIT)
    )
    stale = (
        select(LoginThrottle.key)
        .where(LoginThrottle.window_start < window - timedelta(seconds=WINDOW_SECONDS))
        .order_by(LoginThrottle.window_start)
        .limit(64)
        .with_for_update(skip_locked=True)
    )
    db.execute(delete(LoginThrottle).where(LoginThrottle.key.in_(stale)))
    db.commit()
    return None if allowed else max(1, start + WINDOW_SECONDS - epoch)
