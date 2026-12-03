from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import distinct, func, select

from app.api.v1.routes.projects import STATUS_FROM_DB
from app.api.v1.screenshot_links import screenshot_links
from app.core.security import DB, Principal, User
from app.db.assessor_reports import COMPLETED_STATUSES
from app.db.models import AuditProject, ProjectAssignment, ProjectWork, Screenshot, Surveillance

router = APIRouter(prefix="/assessor/me", tags=["Assessor workspace"])
INDIA_TZ = timezone(timedelta(hours=5, minutes=30))


def own_workspace(user: User) -> Principal:
    if user.account.role != "assessor":
        raise HTTPException(403, "Sign in as an assessor to open this workspace.")
    return user


AssessorUser = Annotated[Principal, Depends(own_workspace)]


@router.get("/dashboard")
def dashboard(user: AssessorUser, db: DB):
    owner = user.account.id
    today = datetime.now(INDIA_TZ).date()
    complete = func.lower(func.btrim(Surveillance.status)).in_(COMPLETED_STATUSES)
    location = func.nullif(func.lower(func.btrim(Surveillance.location)), "")
    stats = db.execute(
        select(func.count().filter(complete).label("total_completed"),
               func.count().filter(complete, Surveillance.date == today).label("today_completed"),
               func.count().filter(Surveillance.outcome == "nc").label("nc_count"),
               func.count().filter(Surveillance.outcome == "full").label("full_count"),
               func.count(distinct(location)).filter(complete).label("locations_covered"))
        .where(Surveillance.assessor_id == owner)
    ).mappings().one()
    rows = db.execute(
        select(Surveillance.id, Surveillance.zed_id, Surveillance.location, Surveillance.date,
               Surveillance.outcome, Surveillance.status, Surveillance.original_screenshot_id)
        .where(Surveillance.assessor_id == owner)
        .order_by(Surveillance.date.desc(), Surveillance.uploaded_at.desc().nulls_last(), Surveillance.id)
        .limit(8)
    ).mappings()
    return {"today": today, "stats": dict(stats), "recent_records": list(rows)}


@router.get("/screenshots")
def my_screenshots(user: AssessorUser, db: DB, offset: int = Query(0, ge=0), limit: int = Query(13, ge=1, le=50)):
    owner = user.account.id
    rows = list(db.execute(
        select(Screenshot.id, Screenshot.uploaded_at, Surveillance.date.label("surveillance_date"))
        .join(Surveillance, Surveillance.id == Screenshot.surveillance_id)
        .where(Surveillance.assessor_id == owner)
        .order_by(Screenshot.uploaded_at.desc().nulls_last(), Screenshot.id)
        .offset(offset).limit(limit)
    ).mappings())
    if not rows:
        return []
    links = screenshot_links()
    records = defaultdict(list)
    for image_id, record_id, zed_id in db.execute(
        select(links.c.screenshot_id, Surveillance.id, Surveillance.zed_id)
        .join(Surveillance, Surveillance.id == links.c.record_id)
        .where(links.c.screenshot_id.in_([row["id"] for row in rows]), Surveillance.assessor_id == owner)
        .order_by(Surveillance.zed_id_key, Surveillance.id)
    ):
        records[image_id].append({"id": record_id, "zed_id": zed_id})
    return [{**row, "records": records[row["id"]]} for row in rows]


@router.get("/projects")
def my_projects(user: AssessorUser, db: DB, offset: int = Query(0, ge=0), limit: int = Query(13, ge=1, le=50)):
    zed = (select(func.count()).select_from(Surveillance)
           .where(Surveillance.assignment_id == ProjectAssignment.id, Surveillance.assessor_id == user.account.id,
                  func.lower(func.btrim(Surveillance.status)).in_(COMPLETED_STATUSES))
           .correlate(ProjectAssignment).scalar_subquery())
    external = (select(func.coalesce(func.sum(ProjectWork.units), 0))
                .where(ProjectWork.assignment_id == ProjectAssignment.id)
                .correlate(ProjectAssignment).scalar_subquery())
    rows = db.execute(
        select(AuditProject.id, AuditProject.project_code, AuditProject.name, AuditProject.client_name,
               AuditProject.project_type, AuditProject.description, AuditProject.location, AuditProject.start_date,
               AuditProject.end_date, AuditProject.status, ProjectAssignment.assigned_at,
               ProjectAssignment.status.label("assignment_status"), (zed + external).label("completed_units"))
        .join(ProjectAssignment, ProjectAssignment.project_id == AuditProject.id)
        .where(ProjectAssignment.assessor_id == user.account.id)
        .order_by(ProjectAssignment.assigned_at.desc(), AuditProject.id).offset(offset).limit(limit)
    ).mappings()
    return [{**row, "status": STATUS_FROM_DB.get(row["status"], row["status"])} for row in rows]


@router.get("/profile")
def profile(user: AssessorUser):
    account = user.account
    return {"full_name": account.full_name, "login_id": account.login_id, "email": account.email,
            "phone": account.phone, "created_at": account.created_at}
