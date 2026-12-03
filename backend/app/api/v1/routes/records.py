from datetime import date
from hashlib import sha256
from io import BytesIO
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from app.api.v1.screenshot_links import screenshot_links
from app.api.v1.schemas import (
    PaymentView, SurveillanceAssessor, SurveillanceDetail, SurveillancePage, SurveillanceRow,
    SurveillanceUpdate, SurveillanceView,
)
from app.api.v1.surveillance_duplicates import (
    SCREENSHOT_CONSTRAINT, ZED_ID_CONSTRAINT, check_zed_ids, duplicate_zed_error, reject_duplicate_screenshot,
)
from app.api.v1.surveillance_intake import MAX_IMAGE_PIXELS, SurveillanceIntake, parse_intake, read_screenshot
from app.core.security import Administrator, DB, Principal, User, require_app_origin
from app.db.models import (
    Account, ActivityLog, Assessor, AuditProject, Invoice, Payment, ProjectAssignment, ProjectWorker,
    Screenshot, Surveillance, SurveillanceScreenshot,
)

router = APIRouter(tags=["Records"])


def owned(statement, model, user: Principal):
    if user.account.role == "administrator":
        return statement
    return statement.where(model.assessor_id == user.account.id)


@router.post("/surveillance", status_code=201, response_model=SurveillanceDetail,
             dependencies=[Depends(require_app_origin)])
def create_surveillance(administrator: Administrator, db: DB,
                        payload: Annotated[SurveillanceIntake, Depends(parse_intake)]):
    content, content_type = read_screenshot(payload.screenshot_base64)
    owner = db.scalar(select(Account.id).join(Assessor, Assessor.user_id == Account.id)
                      .where(Account.id == payload.assessor_id, Account.active.is_(True))
                      .with_for_update(read=True, of=Account))
    if owner is None:
        raise HTTPException(422, "Select an active assessor.")

    digest = sha256(content).hexdigest()
    reject_duplicate_screenshot(db, administrator, digest)
    checks = check_zed_ids(db, administrator, [payload.zed_id])
    if checks[0].status == "duplicate":
        raise duplicate_zed_error(db, administrator, checks)
    record = Surveillance(assessor_id=owner, zed_id=payload.zed_id, company=payload.company,
                          location=payload.location, date=payload.surveillance_date, status=payload.completion_status,
                          outcome=payload.outcome)
    db.add(record)
    try:
        db.flush()
        image = Screenshot(surveillance_id=record.id, uploaded_by=administrator.account.id,
                           content_type=content_type, content=content)
        db.add(image)
        db.flush()
        db.add(SurveillanceScreenshot(record_id=record.id, screenshot_id=image.id))
        db.flush()
        record.original_screenshot_id = image.id
        db.add(ActivityLog(actor_user_id=administrator.account.id, action="surveillance.created",
                           entity_type="surveillance", entity_id=record.id))
        db.commit()
    except IntegrityError as error:
        db.rollback()
        constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        if constraint in {SCREENSHOT_CONSTRAINT, ZED_ID_CONSTRAINT}:
            reject_duplicate_screenshot(db, administrator, digest)
        if constraint == ZED_ID_CONSTRAINT:
            raise duplicate_zed_error(db, administrator, check_zed_ids(db, administrator, [payload.zed_id])) from error
        raise
    return SurveillanceDetail(**SurveillanceView.model_validate(record).model_dump(), screenshots=[image.id])


@router.get("/surveillance", response_model=list[SurveillanceView])
def list_surveillance(user: User, db: DB, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100)):
    query = owned(select(Surveillance), Surveillance, user)
    return list(db.scalars(query.order_by(Surveillance.date.desc(), Surveillance.id).offset(offset).limit(limit)))


SortField = Literal["zed_id", "assessor_name", "assessor_id", "location", "date", "status"]
SORT_COLUMNS = {
    "zed_id": Surveillance.zed_id_key, "assessor_name": func.lower(Account.full_name),
    "assessor_id": Account.login_id, "location": func.lower(Surveillance.location),
    "date": Surveillance.date, "status": Surveillance.outcome,
}


@router.get("/surveillance/manage", response_model=SurveillancePage)
def manage_surveillance(user: User, db: DB, offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100),
                        search: str = Query("", max_length=200, pattern=r"^[^\x00]*$"),
                        start: date | None = None, end: date | None = None, assessor_id: UUID | None = None,
                        location: str = Query("", max_length=300, pattern=r"^[^\x00]*$"),
                        status: Literal["nc", "full", "unclassified"] | None = None,
                        sort: SortField = "date", direction: Literal["asc", "desc"] = "desc",
                        verification: Literal["pending", "verified", "rejected"] | None = None):
    if start and end and start > end:
        raise HTTPException(422, "The end date must be on or after the start date.")
    query = owned(select(Surveillance, Account.full_name, Account.login_id)
                  .join(Account, Account.id == Surveillance.assessor_id), Surveillance, user)
    if term := search.strip():
        query = query.where(or_(
            Surveillance.zed_id.icontains(term, autoescape=True),
            Surveillance.zed_id_key == func.pp_zed_id_key(term),
            Account.full_name.icontains(term, autoescape=True),
            Account.login_id.icontains(term, autoescape=True),
            Surveillance.location.icontains(term, autoescape=True),
            Surveillance.company.icontains(term, autoescape=True),
        ))
    if assessor_id:
        query = query.where(Surveillance.assessor_id == assessor_id)
    if start:
        query = query.where(Surveillance.date >= start)
    if end:
        query = query.where(Surveillance.date <= end)
    if location := location.strip():
        query = query.where(Surveillance.location.icontains(location, autoescape=True))
    if status:
        query = query.where(Surveillance.outcome.is_(None) if status == "unclassified" else Surveillance.outcome == status)
    if verification:
        query = query.where(Surveillance.verification_status == verification)
    total = db.scalar(query.with_only_columns(func.count()))
    order_by = SORT_COLUMNS[sort]
    ordering = order_by.asc() if direction == "asc" else order_by.desc()
    rows = db.execute(query.order_by(ordering.nulls_last(), Surveillance.id).offset(offset).limit(limit))
    return SurveillancePage(total=total, rows=[
        SurveillanceRow(**SurveillanceView.model_validate(record).model_dump(),
                        assessor_name=name, assessor_login_id=login_id)
        for record, name, login_id in rows
    ])


@router.get("/surveillance/manage/assessors", response_model=list[SurveillanceAssessor])
def surveillance_assessors(_: Administrator, db: DB):
    return list(db.execute(select(Account.id, Account.full_name, Account.login_id)
                           .join(Assessor, Assessor.user_id == Account.id)
                           .order_by(func.lower(Account.full_name), Account.login_id)).mappings())


@router.get("/surveillance/{record_id}", response_model=SurveillanceDetail)
def surveillance_detail(record_id: UUID, user: User, db: DB):
    record = db.scalar(owned(select(Surveillance).where(Surveillance.id == record_id), Surveillance, user))
    if record is None:
        raise HTTPException(404, "Surveillance record not found.")
    links = screenshot_links()
    screenshots = list(db.scalars(select(links.c.screenshot_id).where(links.c.record_id == record.id).order_by(links.c.screenshot_id)))
    return SurveillanceDetail(**SurveillanceView.model_validate(record).model_dump(), screenshots=screenshots)


@router.patch("/surveillance/{record_id}", response_model=SurveillanceView,
              dependencies=[Depends(require_app_origin)])
def update_surveillance(record_id: UUID, user: User, db: DB, payload: SurveillanceUpdate):
    changes = payload.model_dump(exclude_unset=True)
    if not changes or any(field in changes and changes[field] is None
                          for field in ("zed_id", "surveillance_date", "outcome")):
        raise HTTPException(422, "Enter a ZED ID or date, choose NC or Full, or update the record details.")
    record = db.scalar(owned(select(Surveillance).where(Surveillance.id == record_id)
                             .with_for_update(), Surveillance, user))
    if record is None:
        raise HTTPException(404, "Surveillance record not found.")

    outcome = changes.pop("outcome", None)
    if "surveillance_date" in changes:
        changes["date"] = changes.pop("surveillance_date")
    changed = [field for field, value in changes.items() if getattr(record, field) != value]
    for field in changed:
        setattr(record, field, changes[field])
    if "zed_id" in changed:
        record.ocr_confidence = None
    if changed:
        db.add(ActivityLog(actor_user_id=user.account.id, action="surveillance.updated", entity_type="surveillance",
                           entity_id=record.id, details={"fields": changed}))
    if outcome and (outcome != record.outcome or record.status != "completed"):
        db.add(ActivityLog(actor_user_id=user.account.id, action="surveillance.status_changed",
                           entity_type="surveillance", entity_id=record.id, occurred_at=func.clock_timestamp(),
                           details={"previous_status": record.outcome or record.status, "new_status": outcome,
                                    "previous_completion_status": record.status, "new_completion_status": "completed"}))
        record.outcome = outcome
        record.status = "completed"

    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) == ZED_ID_CONSTRAINT:
            raise HTTPException(409, "This ZED ID is already recorded.") from error
        raise
    return record


class VerificationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["verified", "rejected"]


@router.patch("/surveillance/{record_id}/verification", response_model=SurveillanceView,
              dependencies=[Depends(require_app_origin)])
def verify_surveillance(record_id: UUID, payload: VerificationUpdate, actor: Administrator, db: DB):
    record = db.scalar(select(Surveillance).where(Surveillance.id == record_id).with_for_update())
    if record is None:
        raise HTTPException(404, "Surveillance record not found.")
    if record.verification_status != payload.status:
        db.add(ActivityLog(actor_user_id=actor.account.id, action="surveillance.verification_changed",
                           entity_type="surveillance", entity_id=record.id,
                           details={"previous_status": record.verification_status, "new_status": payload.status}))
        record.verification_status = payload.status
        db.commit()
    return record


def owned_screenshot(screenshot_id: UUID, user: Principal, db: DB):
    statement = select(Screenshot.content, Screenshot.content_type).join(Surveillance, Screenshot.surveillance_id == Surveillance.id)
    image = db.execute(owned(statement.where(Screenshot.id == screenshot_id), Surveillance, user)).one_or_none()
    if image is None:
        raise HTTPException(404, "Screenshot not found.")
    return image


@router.get("/screenshots/{screenshot_id}")
def screenshot(screenshot_id: UUID, user: User, db: DB):
    image = owned_screenshot(screenshot_id, user, db)
    return Response(image.content, media_type=image.content_type,
                    headers={"Content-Security-Policy": "default-src 'none'; sandbox"})


@router.get("/screenshots/{screenshot_id}/thumbnail")
def screenshot_thumbnail(screenshot_id: UUID, user: User, db: DB):
    image = owned_screenshot(screenshot_id, user, db)
    output = BytesIO()
    try:
        with Image.open(BytesIO(image.content), formats=["PNG", "JPEG", "WEBP"]) as original:
            if original.width * original.height > MAX_IMAGE_PIXELS:
                raise HTTPException(422, "Preview unavailable. Open the original screenshot.")
            preview = ImageOps.exif_transpose(original)
            preview.thumbnail((420, 300))
            preview.convert("RGB").save(output, format="JPEG", quality=78)
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise HTTPException(422, "Preview unavailable. Open the original screenshot.") from error
    return Response(output.getvalue(), media_type="image/jpeg")


@router.get("/payments", response_model=list[PaymentView])
def list_payments(user: User, db: DB, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100)):
    query = owned(select(Payment), Payment, user)
    return list(db.scalars(query.order_by(Payment.date.desc(), Payment.id).offset(offset).limit(limit)))


@router.get("/payments/manage")
def manage_payments(_: Administrator, db: DB, project: UUID | None = None,
                    offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100)):
    project_key = func.coalesce(ProjectAssignment.project_id, Invoice.project_id)
    query = (select(Payment, func.coalesce(Account.full_name, ProjectWorker.full_name).label("payee"),
                    AuditProject.id.label("project_id"), AuditProject.name.label("project_name"))
             .outerjoin(Account, Account.id == Payment.assessor_id)
             .outerjoin(ProjectWorker, ProjectWorker.id == Payment.worker_id)
             .outerjoin(ProjectAssignment, ProjectAssignment.id == Payment.assignment_id)
             .outerjoin(Invoice, Invoice.id == Payment.invoice_id)
             .outerjoin(AuditProject, AuditProject.id == project_key))
    if project:
        query = query.where(project_key == project)
    rows = db.execute(query.order_by(Payment.date.desc(), Payment.id).offset(offset).limit(limit))
    return [{**PaymentView.model_validate(payment).model_dump(mode="json"), "payee": payee,
             "project_id": project_id, "project_name": project_name}
            for payment, payee, project_id, project_name in rows]


@router.get("/payments/{payment_id}", response_model=PaymentView)
def payment_detail(payment_id: UUID, user: User, db: DB):
    payment = db.scalar(owned(select(Payment).where(Payment.id == payment_id), Payment, user))
    if payment is None:
        raise HTTPException(404, "Payment not found.")
    return payment
