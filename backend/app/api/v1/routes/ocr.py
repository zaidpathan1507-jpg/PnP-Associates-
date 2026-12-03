from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID, uuid4

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from app.api.v1.surveillance_duplicates import (
    SCREENSHOT_CONSTRAINT, ZedCheck, check_zed_ids, count_duplicates, duplicate_zed_error, log_duplicate,
    reject_duplicate_screenshot,
)
from app.api.v1.surveillance_intake import MAX_ENCODED_BYTES, MAX_REQUEST_BYTES, read_json, read_screenshot
from app.core.config import get_settings
from app.core.security import DB, ISSUER, Principal, User, jwt_secret, now, require_app_origin
from app.core.zed_ocr import LOW_CONFIDENCE, MAX_ROWS, recognize
from app.core.zed_ocr_engine import OcrBusy, OcrFailed, OcrUnavailable
from app.db.models import Account, ActivityLog, Assessor, Screenshot, Surveillance, SurveillanceScreenshot

router = APIRouter(prefix="/surveillance/ocr", tags=["Surveillance OCR"], dependencies=[Depends(require_app_origin)])
AUDIENCE = "pp-associates-screenshot-review"
VERIFIED_FIELDS = ("zed_id", "location", "date", "completion_status", "outcome", "company")


def assessor(user: User) -> Principal:
    if user.account.role != "assessor":
        raise HTTPException(403, "An assessor account is required to upload screenshots for review.")
    return user


AssessorUser = Annotated[Principal, Depends(assessor)]


class ImageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    screenshot_base64: str = Field(min_length=1, max_length=MAX_ENCODED_BYTES, repr=False)


class ReviewedRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate: int | None = Field(default=None, ge=0, lt=MAX_ROWS)
    zed_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00]+$")]
    location: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    company: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    date: date
    completion_status: Literal["completed", "pending", "in_progress"]
    outcome: Literal["nc", "full"] | None = None

    @model_validator(mode="after")
    def check_outcome(self):
        if (self.completion_status == "completed") != (self.outcome is not None):
            raise ValueError("Choose NC or Full for completed records.")
        return self


class Confirmation(ImageInput):
    review_ticket: str = Field(min_length=1, max_length=32_768, repr=False)
    verified: Literal[True]
    rows: list[ReviewedRow] = Field(min_length=1, max_length=MAX_ROWS)


class DuplicateCheckInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    zed_ids: list[Annotated[str, StringConstraints(max_length=120, pattern=r"^[^\x00]*$")]] = Field(max_length=MAX_ROWS)


class Saved(BaseModel):
    screenshot_id: UUID
    record_ids: list[UUID]
    skipped: list[ZedCheck]


async def read_duplicate_check(request: Request) -> DuplicateCheckInput:
    return await read_json(request, DuplicateCheckInput, 80_000, "Check the submitted ZED IDs.",
                           too_large="The duplicate check is limited to 100 ZED IDs.")


@router.post("/check", response_model=list[ZedCheck])
def check(user: User, db: DB, payload: Annotated[DuplicateCheckInput, Depends(read_duplicate_check)]):
    return check_zed_ids(db, user, payload.zed_ids)


async def read_preview(request: Request) -> ImageInput:
    return await read_json(request, ImageInput, MAX_REQUEST_BYTES, "Select a valid screenshot.")


async def read_confirmation(request: Request) -> Confirmation:
    return await read_json(request, Confirmation, MAX_ENCODED_BYTES + 380_000,
                           "Confirm the review and check each row's ZED ID, location, date and completion status.")


def validated_image(encoded: str) -> tuple[bytes, str]:
    try:
        content, mime = read_screenshot(encoded)
    except HTTPException as error:
        if error.detail == "Upload a valid PNG, JPEG or WebP screenshot.":
            raise HTTPException(422, "Upload a valid PNG, JPG or JPEG screenshot.") from error
        raise
    if mime not in {"image/png", "image/jpeg"}:
        raise HTTPException(422, "Use a PNG, JPG or JPEG screenshot.")
    return content, mime


def review_candidates(ticket: str, user: Principal, digest: str) -> list[dict]:
    try:
        claims = jwt.decode(ticket, jwt_secret(), algorithms=["HS256"], audience=AUDIENCE, issuer=ISSUER,
                            options={"require": ["exp", "iat", "sub", "sid", "sha256", "candidates"]})
    except jwt.InvalidTokenError as error:
        raise HTTPException(422, "This review expired or is invalid. Run OCR again to start a new review.") from error
    if claims["sub"] != str(user.account.id) or claims["sid"] != str(user.session.id) or claims["sha256"] != digest:
        raise HTTPException(422, "This review does not match the current session and screenshot.")
    return claims["candidates"]


@router.post("/preview")
def preview(user: AssessorUser, db: DB, payload: Annotated[ImageInput, Depends(read_preview)]):
    content, _ = validated_image(payload.screenshot_base64)
    digest = sha256(content).hexdigest()
    reject_duplicate_screenshot(db, user, digest)
    # Release the read transaction while the OCR subprocess works.
    owner_id, session_id, login_id = user.account.id, user.session.id, user.account.login_id
    db.rollback()
    try:
        rows = recognize(content, get_settings())
    except OcrBusy as error:
        raise HTTPException(503, str(error), headers={"Retry-After": "5"}) from error
    except OcrUnavailable as error:
        raise HTTPException(503, str(error)) from error
    except OcrFailed as error:
        raise HTTPException(422, str(error)) from error

    checks = check_zed_ids(db, user, [row["zed_id"] for row in rows])
    log_duplicate(db, user, "ids", count_duplicates(checks), "preview")
    issued_at = now()
    ticket = jwt.encode({
        "sub": str(owner_id), "sid": str(session_id), "sha256": digest,
        "iss": ISSUER, "aud": AUDIENCE, "iat": issued_at, "exp": issued_at + timedelta(hours=1),
        "candidates": [{"zed_id": row["zed_id"], "confidence": row["confidence"]["zed_id"]} for row in rows],
    }, jwt_secret(), algorithm="HS256")
    return {
        "assessor_id": login_id,
        "review_ticket": ticket,
        "low_confidence_threshold": LOW_CONFIDENCE,
        "duplicate_checks": checks,
        "rows": [{**dict.fromkeys(VERIFIED_FIELDS), **row, "candidate": index} for index, row in enumerate(rows)],
    }


def create_records(db: DB, user: Principal, rows: list[ReviewedRow], candidates: list[dict],
                   content: bytes, mime: str, digest: str) -> Saved:
    owner = db.scalar(select(Account.id).join(Assessor, Assessor.user_id == Account.id)
                      .where(Account.id == user.account.id, Account.active.is_(True), Account.role == "assessor")
                      .with_for_update(read=True, of=Account))
    if owner is None:
        raise HTTPException(403, "An active assessor account is required.")

    reject_duplicate_screenshot(db, user, digest)
    review_ids = [row.zed_id for row in rows]
    checks = check_zed_ids(db, user, review_ids)
    inserts = []
    candidate_numbers = set()
    for row, checked in zip(rows, checks, strict=True):
        if checked.status != "available":
            continue
        confidence = None
        if row.candidate is not None:
            if row.candidate >= len(candidates) or row.candidate in candidate_numbers:
                raise HTTPException(422, "An OCR candidate is invalid or was selected more than once.")
            candidate_numbers.add(row.candidate)
            candidate = candidates[row.candidate]
            if row.zed_id.upper() == candidate["zed_id"] and candidate["confidence"] is not None:
                confidence = Decimal(candidate["confidence"]) / 100
        inserts.append((checked.zed_id, {
            "id": uuid4(), "assessor_id": owner, "zed_id": row.zed_id, "company": row.company,
            "location": row.location, "surveillance_date": row.date, "completion_status": row.completion_status,
            "outcome": row.outcome, "ocr_confidence": confidence, "verification_status": "verified",
        }))
    if not inserts:
        reject_duplicate_screenshot(db, user, digest)
        raise duplicate_zed_error(db, user, checks)

    try:
        # Consistent key order keeps overlapping batches from taking unique-index locks in opposite order.
        statement = insert(Surveillance.__table__).values([values for _, values in sorted(inserts)])
        inserted = dict(db.execute(statement.on_conflict_do_nothing(index_elements=[Surveillance.zed_id_key])
                                   .returning(Surveillance.zed_id_key, Surveillance.id)).all())
        if len(inserted) < len(inserts):
            # Read committed visibility now includes concurrent inserts the index rejected.
            refreshed = check_zed_ids(db, user, review_ids)
            checks = [new if old.status == "available" and old.zed_id not in inserted else old
                      for old, new in zip(checks, refreshed, strict=True)]
        if not inserted:
            reject_duplicate_screenshot(db, user, digest)
            raise duplicate_zed_error(db, user, checks)

        record_ids = [inserted[key] for key, _ in inserts if key in inserted]
        image = Screenshot(surveillance_id=record_ids[0], uploaded_by=owner, content_type=mime, content=content)
        db.add(image)
        db.flush()
        db.add_all(SurveillanceScreenshot(record_id=record_id, screenshot_id=image.id) for record_id in record_ids)
        db.flush()
        db.execute(update(Surveillance).where(Surveillance.id.in_(record_ids)).values(original_screenshot_id=image.id))
        db.add_all(ActivityLog(actor_user_id=owner, action="surveillance.ocr_confirmed",
                               entity_type="surveillance", entity_id=record_id) for record_id in record_ids)
        result = Saved(screenshot_id=image.id, record_ids=record_ids,
                       skipped=[check for check in checks if check.status != "available"])
        log_duplicate(db, user, "ids", count_duplicates(result.skipped), "save", independent=False)
        db.commit()
        return result
    except IntegrityError as error:
        db.rollback()
        constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
        if constraint == SCREENSHOT_CONSTRAINT:
            reject_duplicate_screenshot(db, user, digest)
        raise

@router.post("/confirm", status_code=201, response_model=Saved)
def confirm(user: AssessorUser, db: DB, payload: Annotated[Confirmation, Depends(read_confirmation)]):
    content, mime = validated_image(payload.screenshot_base64)
    digest = sha256(content).hexdigest()
    candidates = review_candidates(payload.review_ticket, user, digest)
    return create_records(db, user, payload.rows, candidates, content, mime, digest)
