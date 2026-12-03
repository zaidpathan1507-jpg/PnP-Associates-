from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.api.v1.schemas import AccountStatus, AdministratorCreate, AssessorView
from app.core.accounts import ensure_email_available, revoke_account_access
from app.core.security import Administrator, DB, PASSWORD_HASHER, require_app_origin
from app.db.models import Account, ActivityLog

router = APIRouter(prefix="/admin/accounts", tags=["Administrator accounts"])


@router.get("", response_model=list[AssessorView])
def accounts(_: Administrator, db: DB, offset: int = Query(0, ge=0)):
    return db.scalars(select(Account).where(Account.role == "administrator")
                      .order_by(Account.full_name, Account.id).offset(offset).limit(51)).all()


@router.post("", response_model=AssessorView, status_code=201, dependencies=[Depends(require_app_origin)])
def create_account(payload: AdministratorCreate, actor: Administrator, db: DB):
    account = Account(login_id=payload.login_id.upper(), full_name=payload.full_name, email=str(payload.email),
                      role="administrator", active=True, password_hash=PASSWORD_HASHER.hash(payload.password.get_secret_value()))
    try:
        active_actor = db.scalar(select(Account.id).where(Account.id == actor.account.id,
                                                         Account.active.is_(True)).with_for_update(read=True))
        if active_actor is None:
            raise HTTPException(403, "An active administrator account is required.")
        ensure_email_available(db, account.email)
        db.add(account)
        db.flush()
        db.add(ActivityLog(actor_user_id=actor.account.id, action="account.admin_created",
                           entity_type="account", entity_id=account.id))
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) not in {"accounts_login_id_key", "users_login_id_key"}:
            raise
        raise HTTPException(409, "This sign-in ID is already in use.") from error
    return account


@router.patch("/{account_id}/status", response_model=AssessorView, dependencies=[Depends(require_app_origin)])
def set_status(account_id: UUID, payload: AccountStatus, actor: Administrator, db: DB):
    if actor.account.id == account_id and not payload.active:
        raise HTTPException(409, "You cannot deactivate your own administrator account.")
    db.execute(text("SELECT pg_advisory_xact_lock(1760194023)"))
    # Recheck after the lock in case a simultaneous request deactivated the acting administrator.
    acting = db.scalar(select(Account.id).where(Account.id == actor.account.id, Account.active.is_(True)))
    if acting is None:
        raise HTTPException(403, "An active administrator account is required.")
    account = db.scalar(select(Account).where(Account.id == account_id, Account.role == "administrator").with_for_update())
    if not account:
        raise HTTPException(404, "Administrator account not found.")
    if account.active != payload.active:
        if payload.active:
            ensure_email_available(db, account.email, account_id=account.id)
        account.active = payload.active
        if not account.active:
            revoke_account_access(db, account.id)
        db.add(ActivityLog(actor_user_id=actor.account.id, action="account.admin_status_changed",
                           entity_type="account", entity_id=account.id, details={"active": account.active}))
        db.commit()
    return account
