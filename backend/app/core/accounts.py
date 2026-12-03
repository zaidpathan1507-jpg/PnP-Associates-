from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.api.v1.schemas import AssessorRegistration
from app.core.security import PASSWORD_HASHER
from app.db.models import Account, Assessor, AuthSession, PasswordResetToken


def ensure_email_available(db: Session, email: str, *, account_id: UUID | None = None) -> None:
    # Serialize writes for the same address without changing historical accounts with shared email.
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(func.lower(email), 1009131))))
    duplicates = select(Account.id).where(func.lower(Account.email) == func.lower(email))
    if account_id is not None:
        duplicates = duplicates.where(Account.id != account_id)
    if db.scalar(duplicates.limit(1)) is not None:
        raise HTTPException(409, "This email can't be used for this account. Try signing in or contact your administrator.")


def add_assessor(db: Session, details: AssessorRegistration, login_id: str, *, active: bool) -> Account:
    ensure_email_available(db, str(details.email))
    account = Account(login_id=login_id, full_name=details.full_name, email=str(details.email),
                      phone=details.phone, active=active, role="assessor",
                      password_hash=PASSWORD_HASHER.hash(details.password.get_secret_value()))
    db.add(account)
    db.flush()
    db.add(Assessor(user_id=account.id))
    return account

def revoke_account_access(db: Session, account_id: UUID) -> None:
    db.execute(delete(PasswordResetToken).where(PasswordResetToken.account_id == account_id))
    db.execute(delete(AuthSession).where(AuthSession.account_id == account_id))
