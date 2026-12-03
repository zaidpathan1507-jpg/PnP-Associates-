from datetime import timedelta
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import delete, func, select

from app.api.v1.rate_limit import consume_limits, request_address
from app.api.v1.schemas import AccountView, AssessorRegistration, Login, RegistrationReceipt, SessionView
from app.core.accounts import add_assessor
from app.core.config import get_settings
from app.core.security import (
    DB, User, cookie_name, dummy_hash, encode_token, jwt_secret, now,
    password_matches, read_token, require_app_origin, secure_cookie,
)
from app.db.models import Account, ActivityLog, AuthSession

router = APIRouter(prefix="/auth", tags=["Authentication"])
app_origin = Depends(require_app_origin)


def throttle(db: DB, request: Request, login_id: str) -> None:
    address = request_address(request)
    consume_limits(db, [(f"address:{address}", 40), (f"account:{address}:{login_id}", 8), (f"id:{login_id}", 40)])


@router.post("/register", response_model=RegistrationReceipt, status_code=201, dependencies=[app_origin])
def register(payload: AssessorRegistration, request: Request, db: DB):
    jwt_secret()
    address = request_address(request)
    consume_limits(db, [(f"registration:{address}", 5)])
    login_id = f"ASR-{uuid4().hex[:16].upper()}"
    account = add_assessor(db, payload, login_id, active=True)
    db.add(ActivityLog(actor_user_id=account.id, action="assessor.signed_up",
                       entity_type="assessor", entity_id=account.id))
    db.commit()
    return RegistrationReceipt(login_id=login_id)


@router.post("/login", response_model=SessionView, dependencies=[app_origin])
def login(payload: Login, request: Request, response: Response, db: DB):
    secret = jwt_secret()
    identifier = payload.identifier
    throttle(db, request, identifier.casefold())
    identity_match = (func.lower(Account.email) == func.lower(identifier) if "@" in identifier
                      else Account.login_id == identifier.upper())
    matches = db.scalars(select(Account).where(identity_match, Account.active.is_(True)).limit(2)).all()
    account = matches[0] if len(matches) == 1 else None
    encoded = account.password_hash if account else dummy_hash()
    valid = password_matches(encoded, payload.password.get_secret_value())
    invalid_credentials = HTTPException(401, "Invalid email or password.")
    if not valid or not account:
        raise invalid_credentials

    # Serialize issuance with account deactivation and password changes.
    account = db.scalar(select(Account).where(Account.id == account.id, identity_match).with_for_update()
                        .execution_options(populate_existing=True))
    if not account or not account.active or account.password_hash != encoded:
        raise invalid_credentials

    minute_limit = get_settings().session_minutes
    db.execute(delete(AuthSession).where(AuthSession.account_id == account.id, AuthSession.expires_at <= now()))
    previous = read_token(request)
    if previous:
        subject, session_id = previous
        db.execute(delete(AuthSession).where(AuthSession.id == session_id, AuthSession.account_id == subject))

    session = AuthSession(account_id=account.id, expires_at=now() + timedelta(minutes=minute_limit))
    db.add(session)
    db.commit()
    response.set_cookie(cookie_name(), encode_token(session, secret), httponly=True,
                        secure=secure_cookie(), samesite="strict", max_age=minute_limit * 60, path="/")
    return SessionView(user=AccountView.model_validate(account), expires_at=session.expires_at)


@router.get("/me", response_model=SessionView)
def me(user: User):
    return SessionView(user=AccountView.model_validate(user.account), expires_at=user.session.expires_at)


@router.post("/logout", status_code=204, dependencies=[app_origin])
def logout(request: Request, db: DB):
    identity = read_token(request)
    if identity:
        subject, session_id = identity
        db.execute(delete(AuthSession).where(AuthSession.id == session_id, AuthSession.account_id == subject))
        db.commit()
    response = Response(status_code=204)
    response.delete_cookie(cookie_name(), path="/", secure=secure_cookie(), httponly=True, samesite="strict")
    return response
