from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.v1.screenshot_links import screenshot_links
from app.api.v1.schemas import AccountStatus, AssessorCreate, AssessorView, FullName, LoginID, PaymentView, SurveillanceView
from app.api.v1.assessor_export import workbook_bytes
from app.core.accounts import add_assessor, ensure_email_available, revoke_account_access
from app.core.security import Administrator, DB, require_app_origin
from app.db.assessor_reports import (Filters, assessor_account_query, directory_totals, report_payments, report_projects,
                                     report_records, surveillance_counts)
from app.db.models import Account, ActivityLog, AuditProject, Payment, ProjectAssignment, Screenshot, Surveillance

router = APIRouter(prefix="/assessors", tags=["Assessors"])
app_origin = Depends(require_app_origin)


class Balance(BaseModel):
    currency: str
    amount: Decimal


class DirectoryEntry(AssessorView):
    total_zed_ids: int
    full_completed: int
    nc_count: int
    last_activity: datetime | None
    outstanding: list[Balance]


class HistoryEntry(SurveillanceView):
    project_id: UUID | None
    project_name: str | None
    screenshots: list[UUID]


class ProjectEntry(BaseModel):
    id: UUID
    project_code: str
    name: str
    client_name: str
    status: str
    assigned_at: datetime


class HistoryTotals(BaseModel):
    total_zed_ids: int
    completed_zed_ids: int
    full_completed: int
    nc_count: int


class Profile(BaseModel):
    assessor: DirectoryEntry
    totals: HistoryTotals
    locations: list[str]
    projects: list[ProjectEntry]
    surveillance: list[HistoryEntry]
    payments: list[PaymentView]


class AssessorUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    full_name: FullName
    assessor_id: LoginID
    email: EmailStr = Field(max_length=254)
    phone: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\+?[0-9]{7,15}$")] | None


class ProjectLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: UUID | None


def filters(start: date | None = None, end: date | None = None, project: UUID | None = None,
            location: str = Query("", max_length=300), completion: Literal["completed", "open"] | None = None):
    if start and end and start > end:
        raise HTTPException(422, "Start date must be on or before the end date.")
    return Filters(start=start, end=end, project=project, location=location, completion=completion)


ReportFilters = Annotated[Filters, Depends(filters)]


def find_assessor(db: DB, account_id: UUID, lock: bool = False):
    query = assessor_account_query().where(Account.id == account_id)
    if lock:
        query = query.with_for_update(of=Account)
    account = db.scalar(query)
    if account is None:
        raise HTTPException(404, "Assessor not found.")
    return account


def directory_entry(account, totals):
    return DirectoryEntry(**AssessorView.model_validate(account).model_dump(), **totals[account.id])


@router.get("", response_model=list[DirectoryEntry])
def list_assessors(_: Administrator, db: DB, offset: int = Query(0, ge=0),
                   limit: int = Query(50, ge=1, le=100), active: bool | None = None,
                   search: str = Query("", max_length=120)):
    query = assessor_account_query()
    if active is not None:
        query = query.where(Account.active.is_(active))
    if name := search.strip():
        query = query.where(Account.full_name.icontains(name, autoescape=True) | Account.login_id.icontains(name, autoescape=True))
    accounts = list(db.scalars(query.order_by(Account.registration_pending.desc(), Account.full_name, Account.id)
                               .offset(offset).limit(limit)))
    totals = directory_totals(db, accounts)
    return [directory_entry(account, totals) for account in accounts]


@router.get("/{account_id}", response_model=Profile)
def profile(account_id: UUID, _: Administrator, db: DB, selected: ReportFilters,
            surveillance_offset: int = Query(0, ge=0), payment_offset: int = Query(0, ge=0),
            limit: int = Query(26, ge=1, le=100)):
    account = find_assessor(db, account_id)
    records = report_records(account_id, selected)
    totals = surveillance_counts(db, records)
    locations_query = records.with_only_columns(Surveillance.location).where(Surveillance.location.is_not(None)).distinct()
    locations = list(db.scalars(locations_query.order_by(Surveillance.location)))
    history = db.execute(records.add_columns(AuditProject.id, AuditProject.name)
                         .outerjoin(ProjectAssignment, ProjectAssignment.id == Surveillance.assignment_id)
                         .outerjoin(AuditProject, AuditProject.id == ProjectAssignment.project_id)
                         .order_by(Surveillance.date.desc(), Surveillance.id).offset(surveillance_offset).limit(limit)).all()
    images: dict[UUID, list[UUID]] = {}
    if history:
        links = screenshot_links()
        for record_id, image_id in db.execute(select(links.c.record_id, Screenshot.id)
            .join(links, links.c.screenshot_id == Screenshot.id)
            .where(links.c.record_id.in_([row[0].id for row in history]))
            .order_by(Screenshot.uploaded_at.desc().nulls_last(), Screenshot.id)):
            images.setdefault(record_id, []).append(image_id)
    return Profile(assessor=directory_entry(account, directory_totals(db, [account])), totals=totals, locations=locations,
                   projects=list(db.execute(report_projects(account_id)).mappings()),
                   surveillance=[HistoryEntry(**SurveillanceView.model_validate(record).model_dump(),
                       project_id=project_id, project_name=name, screenshots=images.get(record.id, []))
                       for record, project_id, name in history],
                   payments=list(db.scalars(report_payments(account_id, selected).offset(payment_offset).limit(limit))))


@router.get("/{account_id}/report.xlsx")
def export_report(account_id: UUID, _: Administrator, db: DB, selected: ReportFilters):
    account = find_assessor(db, account_id)
    return Response(workbook_bytes(db, account, selected),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="assessor-{account.login_id}.xlsx"'})


@router.patch("/{account_id}", response_model=AssessorView, dependencies=[app_origin])
def update_assessor(account_id: UUID, payload: AssessorUpdate, administrator: Administrator, db: DB):
    account = find_assessor(db, account_id, lock=True)
    values = dict(full_name=payload.full_name, login_id=payload.assessor_id.upper(), email=str(payload.email), phone=payload.phone)
    changed = [key for key, value in values.items() if getattr(account, key) != value]
    if changed:
        if "email" in changed and account.email.lower() != values["email"].lower():
            ensure_email_available(db, values["email"], account_id=account.id)
        for key in changed:
            setattr(account, key, values[key])
        if "login_id" in changed or "email" in changed:
            revoke_account_access(db, account.id)
        db.add(ActivityLog(actor_user_id=administrator.account.id, action="assessor.updated",
                           entity_type="assessor", entity_id=account.id, details={"fields": changed}))
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if getattr(error.orig, "sqlstate", None) != "23505":
            raise
        raise HTTPException(409, "This Assessor ID or pending registration email is already in use.") from error
    return account


@router.post("/{account_id}/projects", status_code=201, dependencies=[app_origin])
def assign_project(account_id: UUID, payload: ProjectLink, administrator: Administrator, db: DB):
    if payload.project_id is None or db.get(AuditProject, payload.project_id, with_for_update={"key_share": True}) is None:
        raise HTTPException(404, "Audit project not found.")
    account = find_assessor(db, account_id, lock=True)
    if not account.active:
        raise HTTPException(409, "Activate the assessor before assigning a project.")
    if db.scalar(select(ProjectAssignment.id).where(ProjectAssignment.assessor_id == account_id,
                                                    ProjectAssignment.project_id == payload.project_id)):
        raise HTTPException(409, "This project is already assigned to the assessor.")
    db.add(ProjectAssignment(assessor_id=account_id, project_id=payload.project_id))
    db.add(ActivityLog(actor_user_id=administrator.account.id, action="assessor.project_assigned",
                       entity_type="assessor", entity_id=account_id, details={"project_id": str(payload.project_id)}))
    db.commit()
    return {"project_id": payload.project_id}


@router.patch("/{account_id}/surveillance/{record_id}/project", dependencies=[app_origin])
def link_record(account_id: UUID, record_id: UUID, payload: ProjectLink, administrator: Administrator, db: DB):
    record = db.scalar(select(Surveillance).where(Surveillance.assessor_id == account_id, Surveillance.id == record_id).with_for_update())
    if record is None:
        raise HTTPException(404, "Surveillance record not found.")
    assignment_id = None
    if payload.project_id:
        assignment_id = db.scalar(select(ProjectAssignment.id).where(ProjectAssignment.assessor_id == account_id,
                                                                     ProjectAssignment.project_id == payload.project_id))
        if assignment_id is None:
            raise HTTPException(422, "Assign this project to the assessor first.")
    if record.assignment_id != assignment_id:
        record.assignment_id = assignment_id
        db.add(ActivityLog(actor_user_id=administrator.account.id, action="assessor.record_project_updated",
                           entity_type="assessor", entity_id=account_id, details={"record_id": str(record_id)}))
    db.commit()
    return {"project_id": payload.project_id}


@router.post("", response_model=AssessorView, status_code=201, dependencies=[app_origin])
def create_assessor(payload: AssessorCreate, administrator: Administrator, db: DB):
    try:
        account = add_assessor(db, payload, payload.assessor_id.upper(), active=payload.active)
        db.add(ActivityLog(actor_user_id=administrator.account.id, action="assessor.created",
                           entity_type="assessor", entity_id=account.id, details={"active": account.active}))
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if getattr(error.orig, "sqlstate", None) != "23505":
            raise
        raise HTTPException(409, "This Assessor ID is already in use.") from error
    return account


@router.patch("/{account_id}/status", response_model=AssessorView, dependencies=[app_origin])
def set_status(account_id: UUID, payload: AccountStatus, administrator: Administrator, db: DB):
    account = find_assessor(db, account_id, lock=True)
    if account.registration_pending or account.active != payload.active:
        action = "assessor.status_changed"
        if account.registration_pending:
            action = "assessor.approved" if payload.active else "assessor.rejected"
        if payload.active:
            ensure_email_available(db, account.email, account_id=account.id)
        account.registration_pending = False
        account.active = payload.active
        db.add(ActivityLog(actor_user_id=administrator.account.id, action=action,
                           entity_type="assessor", entity_id=account.id, details={"active": account.active}))
    if not account.active:
        revoke_account_access(db, account.id)
    db.commit()
    return account
