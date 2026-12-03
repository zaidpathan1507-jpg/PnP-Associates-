from datetime import timedelta
from hashlib import sha256
import logging
from secrets import token_urlsafe
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.v1.rate_limit import consume_limits, request_address
from app.core.accounts import revoke_account_access
from app.core.config import get_settings
from app.core.reset_mail import send_reset_email
from app.core.security import DB, PASSWORD_HASHER, cookie_name, now, require_app_origin, secure_cookie
from app.db.models import Account, ActivityLog, PasswordResetToken

router = APIRouter(prefix="/auth/password-reset", tags=["Authentication"], dependencies=[Depends(require_app_origin)])
logger = logging.getLogger(__name__)
RECEIPT = "If this account is eligible and email recovery is configured, a reset link will be sent. You can also contact your administrator."


class ResetRequest(BaseModel):
    identifier: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=254)]


class ResetConfirmation(BaseModel):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$", repr=False)
    password: str = Field(min_length=12, max_length=128, repr=False)


def issue_reset(db: DB, account: Account, public_url: str) -> str:
    token = token_urlsafe(32)
    # Keep valid links usable until one succeeds. This prevents repeated requests invalidating a delivered link.
    db.execute(delete(PasswordResetToken).where(PasswordResetToken.expires_at <= now()))
    db.add(PasswordResetToken(token_hash=sha256(token.encode()).hexdigest(), account_id=account.id,
                              expires_at=now() + timedelta(minutes=20)))
    return f"{public_url}/reset-password#token={token}"


@router.post("/request", status_code=202)
def request_reset(payload: ResetRequest, request: Request, background: BackgroundTasks, db: DB):
    address = request_address(request)
    consume_limits(db, [(f"reset:request:ip:{address}", 12)])
    background.add_task(deliver_reset_link, db.get_bind(), payload.identifier)
    return {"message": RECEIPT}


def deliver_reset_link(bind, identifier: str) -> None:
    settings = get_settings()
    if not settings.smtp_host or not settings.reset_public_url:
        return
    try:
        with Session(bind=bind) as db:
            term = (func.lower(Account.email) == identifier.lower()) if "@" in identifier else (Account.login_id == identifier.upper())
            matches = db.scalars(select(Account).where(Account.active.is_(True), term).limit(2)).all()
            if len(matches) != 1:
                return
            account_id = matches[0].id
            try:
                consume_limits(db, [(f"reset:delivery:{account_id}", 3)])
            except HTTPException as error:
                if error.status_code != 429:
                    raise
                return
            account = db.scalar(select(Account).where(Account.id == account_id, Account.active.is_(True)).with_for_update())
            if not account:
                return
            # A shared address cannot establish ownership of either account.
            shared_address = db.scalar(select(Account.id).where(
                Account.active.is_(True), Account.id != account_id, func.lower(Account.email) == account.email.lower(),
            ).limit(1))
            if shared_address:
                return
            email = account.email
            link = issue_reset(db, account, settings.reset_public_url)
            db.commit()
        send_reset_email(settings, email, link)
    except SQLAlchemyError:
        logger.error("Could not prepare a password reset email.")


@router.post("/confirm", status_code=204)
def confirm_reset(payload: ResetConfirmation, request: Request, db: DB):
    consume_limits(db, [(f"reset:confirm:ip:{request_address(request)}", 15)])
    digest = sha256(payload.token.encode()).hexdigest()
    account_id = db.scalar(select(PasswordResetToken.account_id).where(
        PasswordResetToken.token_hash == digest, PasswordResetToken.expires_at > now(),
    ))
    account = db.scalar(select(Account).where(Account.id == account_id, Account.active.is_(True)).with_for_update()) if account_id else None
    invalid = HTTPException(400, "This reset link is invalid or has expired. Request a new link.")
    if not account:
        raise invalid
    used = db.scalar(delete(PasswordResetToken).where(
        PasswordResetToken.token_hash == digest, PasswordResetToken.account_id == account.id,
        PasswordResetToken.expires_at > now(),
    ).returning(PasswordResetToken.token_hash))
    if not used:
        raise invalid
    account.password_hash = PASSWORD_HASHER.hash(payload.password)
    revoke_account_access(db, account.id)
    db.add(ActivityLog(actor_user_id=account.id, action="account.password_reset", entity_type="account", entity_id=account.id))
    db.commit()
    response = Response(status_code=204)
    response.delete_cookie(cookie_name(), path="/", secure=secure_cookie(), httponly=True, samesite="strict")
    return response
