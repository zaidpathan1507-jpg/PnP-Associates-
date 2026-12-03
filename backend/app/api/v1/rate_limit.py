from hashlib import sha256
from ipaddress import ip_address
from secrets import randbelow

from fastapi import HTTPException, Request
from sqlalchemy import case, delete, select
from sqlalchemy.dialects.postgresql import insert

from app.core.config import get_settings
from app.core.security import DB, now, read_token
from app.db.models import AuthSession, LoginLimit

WINDOW_SECONDS = 300


def request_address(request: Request) -> str:
    try:
        address = ip_address(request.client.host if request.client else "")
        # Aggregate IPv6 clients by network so rotating interface IDs cannot reset the quota.
        return str(address.ipv4_mapped or (int(address) >> 64)) if address.version == 6 else str(address)
    except ValueError:
        return "unknown"


def consume_limits(db: DB, limits: list[tuple[str, int]]) -> None:
    instant = int(now().timestamp())
    window, elapsed = divmod(instant, WINDOW_SECONDS)
    if randbelow(256) == 0:
        # Batch cleanup without blocking on buckets currently in use by other workers.
        expired = select(LoginLimit.key).where(LoginLimit.window < window - 12).limit(500).with_for_update(skip_locked=True)
        db.execute(delete(LoginLimit).where(LoginLimit.key.in_(expired)))
    for scope, limit in limits:
        key = sha256(scope.encode()).hexdigest()
        attempt = insert(LoginLimit).values(key=key, window=window, attempts=1)
        attempts = db.scalar(attempt.on_conflict_do_update(
            index_elements=[LoginLimit.key], set_={
                "attempts": case((LoginLimit.window == window, LoginLimit.attempts + 1), else_=1),
                "window": window,
            }, where=(LoginLimit.window != window) | (LoginLimit.attempts < limit),
        ).returning(LoginLimit.attempts))
        if attempts is None:
            db.commit()
            raise HTTPException(429, "Too many requests. Try again shortly.",
                                headers={"Retry-After": str(WINDOW_SECONDS - elapsed)})
    db.commit()


def enforce_api_limit(request: Request, db: DB) -> None:
    path = request.url.path.removeprefix("/api/v1")
    if path in {"/health", "/health/ready"}:
        return
    settings = get_settings()
    address = request_address(request)
    # Every caller is IP-limited. Use a second quota for authenticated callers of expensive APIs.
    limits = [(f"api:ip:{address}", settings.api_requests_per_window)]
    expensive = path.startswith("/surveillance/ocr/") and not path.endswith("/check")
    expensive |= path.startswith("/reports/") or path.endswith(("/export", "/xlsx"))
    if expensive:
        identity = read_token(request)
        if identity and db.scalar(select(AuthSession.id).where(
            AuthSession.id == identity[1], AuthSession.account_id == identity[0], AuthSession.expires_at > now(),
        )):
            limits.append((f"api:expensive:user:{identity[0]}", settings.api_expensive_per_window))
        else:
            limits.append((f"api:expensive:ip:{address}", settings.api_expensive_per_window))
    consume_limits(db, limits)
