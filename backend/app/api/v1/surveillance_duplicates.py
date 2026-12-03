from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.security import Principal
from app.db.models import ActivityLog, Screenshot, Surveillance

ZED_ID_CONSTRAINT = "uq_surveillance_zed_id_normalized"
SCREENSHOT_CONSTRAINT = "uploaded_screenshots_sha256_hash_key"
VerificationStatus = Literal["pending", "verified", "rejected"]


class OriginalRecord(BaseModel):
    record_id: UUID
    uploaded_at: datetime | None
    verification_status: VerificationStatus


class ZedCheck(BaseModel):
    zed_id: str
    status: Literal["available", "duplicate", "repeat", "blank"]
    original: OriginalRecord | None = None


# Restrict metadata within the query. The conflict flag alone is shared across assessors.
ZED_CHECK = text("""
    SELECT input.ordinality, normalized.key, record.id IS NOT NULL AS duplicate,
           CASE WHEN :administrator OR record.assessor_id = :owner THEN record.id END AS original_id,
           CASE WHEN :administrator OR record.assessor_id = :owner
                THEN COALESCE(image.uploaded_at, record.uploaded_at) END AS original_upload,
           CASE WHEN :administrator OR record.assessor_id = :owner
                THEN record.verification_status END AS original_status
    FROM unnest(CAST(:zed_ids AS text[])) WITH ORDINALITY AS input(value, ordinality)
    CROSS JOIN LATERAL (SELECT pp_zed_id_key(input.value) AS key) AS normalized
    LEFT JOIN surveillance_records AS record ON record.zed_id_key = normalized.key
    LEFT JOIN uploaded_screenshots AS image ON image.id = record.original_screenshot_id
    ORDER BY input.ordinality
""")


def check_zed_ids(db: Session, user: Principal, zed_ids: list[str]) -> list[ZedCheck]:
    if not zed_ids:
        return []
    rows = db.execute(ZED_CHECK, {
        "zed_ids": zed_ids, "owner": user.account.id, "administrator": user.account.role == "administrator",
    }).mappings()
    seen: set[str] = set()
    results = []
    for row in rows:
        key = row["key"]
        original = None
        if row["original_id"] is not None:
            original = OriginalRecord(record_id=row["original_id"], uploaded_at=row["original_upload"],
                                      verification_status=row["original_status"])
        if row["duplicate"]:
            status = "duplicate"
        elif not key:
            status = "blank"
        elif key in seen:
            status = "repeat"
        else:
            status = "available"
        seen.add(key)
        results.append(ZedCheck(zed_id=key, status=status, original=original))
    return results


def reject_duplicate_screenshot(db: Session, user: Principal, digest: str) -> None:
    row = db.execute(select(Screenshot.uploaded_at, Surveillance.assessor_id)
                     .join(Surveillance, Surveillance.id == Screenshot.surveillance_id)
                     .where(Screenshot.sha256_hash == digest)).one_or_none()
    if row is None:
        return
    log_duplicate(db, user, "screenshot", 1, "upload")
    authorized = user.account.role == "administrator" or row.assessor_id == user.account.id
    uploaded_at = row.uploaded_at.isoformat() if authorized and row.uploaded_at else None
    raise HTTPException(409, {
        "code": "duplicate_screenshot",
        "message": "An identical screenshot has already been uploaded.",
        "uploaded_at": uploaded_at,
    })


def log_duplicate(db: Session, user: Principal, kind: str, count: int, stage: str, *, independent: bool = True) -> None:
    if not count:
        return
    entry = ActivityLog(actor_user_id=user.account.id, action=f"surveillance.duplicate_{kind}",
                        entity_type="upload", entity_id=uuid4(), details={"count": count, "stage": stage})
    if independent:
        # Rejected uploads still need an audit entry when the request transaction rolls back.
        with Session(bind=db.get_bind()) as audit, audit.begin():
            audit.add(entry)
    else:
        db.add(entry)


def count_duplicates(checks: list[ZedCheck]) -> int:
    return sum(check.status in {"duplicate", "repeat"} for check in checks)


def duplicate_zed_error(db: Session, user: Principal, checks: list[ZedCheck]) -> HTTPException:
    log_duplicate(db, user, "ids", count_duplicates(checks), "save")
    return HTTPException(409, {
        "code": "duplicate_zed_ids",
        "message": "No new ZED IDs were saved. Review the duplicate rows below.",
        "checks": [check.model_dump(mode="json") for check in checks],
    })
