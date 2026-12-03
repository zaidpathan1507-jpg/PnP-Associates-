from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from secrets import token_urlsafe
from typing import Annotated
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Account, AuthSession
from app.db.session import get_db

DB = Annotated[Session, Depends(get_db)]
ISSUER = "pp-associates"
AUDIENCE = "pp-associates-workspace"
PASSWORD_HASHER = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)


def now() -> datetime:
    return datetime.now(timezone.utc)


@lru_cache
def dummy_hash() -> str:
    return PASSWORD_HASHER.hash(token_urlsafe(32))


def password_matches(encoded: str, password: str) -> bool:
    try:
        return PASSWORD_HASHER.verify(encoded, password)
    except VerificationError:
        return False


def jwt_secret() -> str:
    secret = get_settings().jwt_secret
    if secret is None or len(secret.get_secret_value().encode()) < 32:
        raise HTTPException(503, "Authentication is not configured.")
    return secret.get_secret_value()


def secure_cookie() -> bool:
    return get_settings().environment == "production"


def cookie_name() -> str:
    return "__Host-pp_session" if secure_cookie() else "pp_session"


def encode_token(session: AuthSession, secret: str) -> str:
    return jwt.encode({
        "sub": str(session.account_id), "jti": str(session.id), "iss": ISSUER,
        "aud": AUDIENCE, "iat": now(), "exp": session.expires_at,
    }, secret, algorithm="HS256")


def read_token(request: Request) -> tuple[UUID, UUID] | None:
    token = request.cookies.get(cookie_name())
    if not token:
        return None
    try:
        claims = jwt.decode(token, jwt_secret(), algorithms=["HS256"], audience=AUDIENCE,
                            issuer=ISSUER, options={"require": ["exp", "iat", "jti", "sub", "iss", "aud"]})
        return UUID(claims["sub"]), UUID(claims["jti"])
    except (jwt.InvalidTokenError, ValueError, TypeError):
        return None


@dataclass(frozen=True)
class Principal:
    account: Account
    session: AuthSession


def current_user(request: Request, db: DB) -> Principal:
    identity = read_token(request)
    if identity:
        account_id, session_id = identity
        row = db.execute(select(Account, AuthSession).join(AuthSession, AuthSession.account_id == Account.id).where(
            Account.id == account_id, Account.active.is_(True), AuthSession.id == session_id,
            AuthSession.expires_at > now(),
        )).one_or_none()
        if row:
            return Principal(*row)
    raise HTTPException(401, "Sign in to continue.")


User = Annotated[Principal, Depends(current_user)]


def administrator(user: User) -> Principal:
    if user.account.role != "administrator":
        raise HTTPException(403, "Administrator access is required.")
    return user


Administrator = Annotated[Principal, Depends(administrator)]


def require_app_origin(request: Request) -> None:
    if request.headers.get("origin") not in get_settings().app_origins:
        raise HTTPException(403, "Request origin is not allowed.")
