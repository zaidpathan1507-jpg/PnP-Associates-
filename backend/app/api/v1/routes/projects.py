from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
from sqlalchemy import Integer, Uuid, cast, func, literal, null, or_, select, union_all
from sqlalchemy.exc import IntegrityError

from app.api.v1.surveillance_intake import MAX_ENCODED_BYTES, MAX_REQUEST_BYTES, read_json, read_screenshot
from app.core.security import Administrator, DB, require_app_origin
from app.db.assessor_reports import COMPLETED_STATUSES
from app.db.payment_balances import (B, OUTSTANDING_STATUSES, PAID_STATUSES, ensure_funds, ensure_reference, get_payable, lock_assignment)
from app.db.models import Account, ActivityLog, Assessor, AssignmentPayable, AuditProject, Payment, ProjectAssignment, ProjectWork, ProjectWorker, Surveillance

router = APIRouter(prefix="/projects", tags=["Audit projects"])
origin = [Depends(require_app_origin)]
ProjectStatus = Literal["pending", "in_progress", "completed", "on_hold", "planned", "active"]
STATUS_TO_DB = {"pending": "planned", "in_progress": "active"}
STATUS_FROM_DB = {"planned": "pending", "active": "in_progress"}
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00]+$")]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00]+$")]
Amount = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2, allow_inf_nan=False)]


class ProjectView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_code: str
    name: str
    client_name: str
    project_type: str
    description: str | None
    location: str | None
    start_date: date | None
    end_date: date | None
    status: str
    payment_rate: Decimal | None
    total_amount: Decimal | None
    target_units: int | None

    @field_validator("status")
    @classmethod
    def status_label(cls, status):
        return STATUS_FROM_DB.get(status, status)


class AssignPeople(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assessor_ids: list[UUID] = Field(default_factory=list, max_length=100)
    worker_ids: list[UUID] = Field(default_factory=list, max_length=100)
    new_workers: list[Name] = Field(default_factory=list, max_length=50)


class ProjectCreate(AssignPeople):
    project_code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[^\x00]+$")] | None = None
    name: Title
    client_name: Title
    project_type: Name = "General audit"
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000, pattern=r"^[^\x00]*$")] | None = None
    location: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300, pattern=r"^[^\x00]*$")] | None = None
    start_date: date | None = None
    end_date: date | None = None
    status: ProjectStatus = "pending"
    payment_rate: Amount | None = None
    total_amount: Amount | None = None
    target_units: int | None = Field(default=None, ge=1, le=10_000_000)

    @model_validator(mode="after")
    def dates_in_order(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("The deadline cannot precede the start date.")
        return self


class ProjectStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: ProjectStatus


class ProjectWorkInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assignment_id: UUID
    title: Title
    completed_on: date
    units: int = Field(ge=1, le=1_000_000)
    screenshot_base64: str | None = Field(default=None, min_length=1, max_length=MAX_ENCODED_BYTES, repr=False)


class ProjectPaymentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assignment_id: UUID
    reference: Name
    amount: Amount
    date: date
    status: Literal["pending", "paid"]


def audit(db: DB, admin: Administrator, project_id: UUID, action: str, **details):
    db.add(ActivityLog(actor_user_id=admin.account.id, action=f"project.{action}", entity_type="audit_project",
                       entity_id=project_id, details=details))


def existing_project(db: DB, project_id: UUID, lock: bool = False) -> AuditProject:
    project = db.get(AuditProject, project_id, with_for_update={"key_share": True} if lock else None)
    if project is None:
        raise HTTPException(404, "Audit project not found.")
    return project


def add_people(db: DB, project_id: UUID, payload: AssignPeople) -> int:
    assessors, workers = set(payload.assessor_ids), set(payload.worker_ids)
    if assessors:
        active = set(db.scalars(select(Account.id).join(Assessor, Assessor.user_id == Account.id)
                                .where(Account.id.in_(assessors), Account.active.is_(True))
                                .order_by(Account.id).with_for_update(read=True, of=Account)))
        if active != assessors:
            raise HTTPException(422, "Select active assessors for this project.")
    if workers and set(db.scalars(select(ProjectWorker.id).where(ProjectWorker.id.in_(workers)))) != workers:
        raise HTTPException(422, "A selected worker could not be found.")
    current = db.execute(select(ProjectAssignment.assessor_id, ProjectAssignment.worker_id)
                         .where(ProjectAssignment.project_id == project_id)).all()
    existing_assessors, existing_workers = {row.assessor_id for row in current}, {row.worker_id for row in current}
    assignments = [ProjectAssignment(project_id=project_id, assessor_id=account) for account in assessors - existing_assessors]
    assignments.extend(ProjectAssignment(project_id=project_id, worker_id=worker) for worker in workers - existing_workers)
    for name in dict.fromkeys(payload.new_workers):
        worker = ProjectWorker(id=uuid4(), full_name=name)
        db.add(worker)
        assignments.append(ProjectAssignment(project_id=project_id, worker_id=worker.id))
    if payload.new_workers:
        db.flush()
    db.add_all(assignments)
    return len(assignments)


@router.post("", status_code=201, response_model=ProjectView, dependencies=origin)
def create_project(payload: ProjectCreate, admin: Administrator, db: DB):
    values = payload.model_dump(exclude={"assessor_ids", "worker_ids", "new_workers", "project_code", "status"})
    project = AuditProject(**values, project_code=(payload.project_code or "AUD-" + uuid4().hex[:10]).upper(),
                           status=STATUS_TO_DB.get(payload.status, payload.status))
    try:
        db.add(project)
        db.flush()
        added = add_people(db, project.id, payload)
        audit(db, admin, project.id, "created", assigned=added)
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) == "audit_projects_project_code_key":
            raise HTTPException(409, "This project code is already in use.") from error
        raise
    return project


@router.get("", response_model=list[ProjectView])
def projects(_: Administrator, db: DB, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
             search: str = Query("", max_length=120, pattern=r"^[^\x00]*$")):
    statement = select(AuditProject)
    if name := search.strip():
        statement = statement.where(or_(*(field.icontains(name, autoescape=True) for field in
            (AuditProject.name, AuditProject.project_code, AuditProject.project_type, AuditProject.client_name))))
    return list(db.scalars(statement.order_by(AuditProject.project_code, AuditProject.id).offset(offset).limit(limit)))


@router.get("/options")
def options(_: Administrator, db: DB):
    types = db.scalars(select(AuditProject.project_type).distinct().order_by(AuditProject.project_type)).all()
    assessors = db.execute(select(Account.id, Account.full_name, Account.login_id)
                           .join(Assessor, Assessor.user_id == Account.id).where(Account.active.is_(True))
                           .order_by(func.lower(Account.full_name), Account.id)).mappings().all()
    workers = db.execute(select(ProjectWorker.id, ProjectWorker.full_name)
                          .order_by(func.lower(ProjectWorker.full_name), ProjectWorker.id)).mappings().all()
    return {"project_types": list(dict.fromkeys(["ZED Surveillance", "Flipkart Audit", "General audit", *types])),
            "assessors": list(assessors), "workers": list(workers)}


def assignment_rows(db: DB, project_id: UUID):
    return db.execute(select(ProjectAssignment.id, ProjectAssignment.assessor_id, ProjectAssignment.worker_id,
                             Account.login_id, func.coalesce(Account.full_name, ProjectWorker.full_name).label("full_name"),
                             ProjectAssignment.assigned_at, ProjectAssignment.status)
                      .outerjoin(Account, Account.id == ProjectAssignment.assessor_id)
                      .outerjoin(ProjectWorker, ProjectWorker.id == ProjectAssignment.worker_id)
                      .where(ProjectAssignment.project_id == project_id).order_by("full_name", ProjectAssignment.id)).mappings().all()


def payment_summary(db: DB, project_id: UUID):
    return db.execute(select(B.currency, func.sum(B.paid).label("paid"),
                             func.sum(B.outstanding).label("outstanding"), func.sum(B.payable).label("expenses"))
                      .where(B.project_id == project_id, B.payable.is_not(None))
                      .group_by(B.currency).order_by(B.currency)).mappings().all()


@router.get("/{project_id}")
def project_detail(project_id: UUID, _: Administrator, db: DB):
    project = existing_project(db, project_id)
    external_units = db.scalar(select(func.coalesce(func.sum(ProjectWork.units), 0))
                               .join(ProjectAssignment, ProjectAssignment.id == ProjectWork.assignment_id)
                               .where(ProjectAssignment.project_id == project_id))
    zed_units = db.scalar(select(func.count()).select_from(Surveillance)
                          .join(ProjectAssignment, ProjectAssignment.id == Surveillance.assignment_id)
                          .where(ProjectAssignment.project_id == project_id,
                                 func.lower(func.btrim(Surveillance.status)).in_(COMPLETED_STATUSES)))
    amounts = [{**row, **{key: str(row[key]) for key in ("paid", "outstanding", "expenses")}}
               for row in payment_summary(db, project_id)]
    return {**ProjectView.model_validate(project).model_dump(mode="json"),
            "assignments": list(assignment_rows(db, project_id)), "completed_units": external_units + zed_units,
            "expense_totals": amounts}


@router.patch("/{project_id}/status", response_model=ProjectView, dependencies=origin)
def update_status(project_id: UUID, payload: ProjectStatusUpdate, admin: Administrator, db: DB):
    project = existing_project(db, project_id, lock=True)
    status = STATUS_TO_DB.get(payload.status, payload.status)
    if project.status != status:
        audit(db, admin, project_id, "status_changed", previous_status=STATUS_FROM_DB.get(project.status, project.status),
              new_status=STATUS_FROM_DB.get(status, status))
        project.status = status
    db.commit()
    return project


@router.post("/{project_id}/assignments", status_code=201, dependencies=origin)
def assign(project_id: UUID, payload: AssignPeople, admin: Administrator, db: DB):
    existing_project(db, project_id, lock=True)
    added = add_people(db, project_id, payload)
    if added:
        audit(db, admin, project_id, "assigned", count=added)
    db.commit()
    return {"added": added}


def existing_assignment(db: DB, project_id: UUID, assignment_id: UUID) -> ProjectAssignment:
    assignment = db.scalar(select(ProjectAssignment).where(ProjectAssignment.project_id == project_id,
                                                           ProjectAssignment.id == assignment_id))
    if assignment is None:
        raise HTTPException(422, "Choose a person assigned to this project.")
    return assignment


@router.post("/{project_id}/payments", status_code=201, dependencies=origin)
def record_payment(project_id: UUID, payload: ProjectPaymentInput, admin: Administrator, db: DB):
    assignment = lock_assignment(db, payload.assignment_id, project_id)
    ensure_reference(db, assignment.id, "INR", payload.reference)
    if payload.amount <= 0:
        raise HTTPException(422, "Enter a positive payment amount.")
    payable = get_payable(db, assignment.id, "INR")
    if payable is None:
        payable = AssignmentPayable(assignment_id=assignment.id, currency="INR",
                                   total_amount=payload.amount, payable_on=payload.date)
        db.add(payable)
    statuses = (*PAID_STATUSES, *OUTSTANDING_STATUSES) if payload.status == "pending" else PAID_STATUSES
    ensure_funds(db, payable, payload.amount, statuses=statuses)
    payment = Payment(**payload.model_dump(), assessor_id=assignment.assessor_id, worker_id=assignment.worker_id, currency="INR")
    db.add(payment)
    db.flush()
    audit(db, admin, project_id, "payment_recorded", payment_id=str(payment.id), assignment_id=str(assignment.id))
    db.commit()
    return {"id": payment.id}


async def work_input(request: Request) -> ProjectWorkInput:
    return await read_json(request, ProjectWorkInput, MAX_REQUEST_BYTES, "Check the assigned person, title, date and quantity.")


@router.post("/{project_id}/work", status_code=201, dependencies=origin)
def log_work(project_id: UUID, admin: Administrator, db: DB, payload: Annotated[ProjectWorkInput, Depends(work_input)]):
    existing_assignment(db, project_id, payload.assignment_id)
    evidence, mime = read_screenshot(payload.screenshot_base64) if payload.screenshot_base64 else (None, None)
    work = ProjectWork(**payload.model_dump(exclude={"screenshot_base64"}), evidence=evidence, content_type=mime)
    db.add(work)
    db.flush()
    audit(db, admin, project_id, "work_logged", work_id=str(work.id), assignment_id=str(work.assignment_id))
    db.commit()
    return {"id": work.id}


@router.get("/{project_id}/work")
def project_work(project_id: UUID, _: Administrator, db: DB, offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100)):
    existing_project(db, project_id)
    external = (select(ProjectWork.id, ProjectWork.title, ProjectWork.completed_on.label("date"), ProjectWork.units,
                       literal("external").label("kind"), cast(null(), Uuid).label("screenshot_id"),
                       ProjectWork.content_type.is_not(None).label("has_evidence"), ProjectWork.assignment_id)
                .join(ProjectAssignment, ProjectAssignment.id == ProjectWork.assignment_id)
                .where(ProjectAssignment.project_id == project_id))
    zed = (select(Surveillance.id, Surveillance.zed_id.label("title"), Surveillance.date,
                  cast(literal(1), Integer).label("units"), literal("zed").label("kind"), Surveillance.original_screenshot_id,
                  Surveillance.original_screenshot_id.is_not(None).label("has_evidence"), Surveillance.assignment_id)
           .join(ProjectAssignment, ProjectAssignment.id == Surveillance.assignment_id)
           .where(ProjectAssignment.project_id == project_id, func.lower(func.btrim(Surveillance.status)).in_(COMPLETED_STATUSES)))
    work = union_all(external, zed).subquery()
    query = (select(work, func.coalesce(Account.full_name, ProjectWorker.full_name).label("full_name"))
             .join(ProjectAssignment, ProjectAssignment.id == work.c.assignment_id)
             .outerjoin(Account, Account.id == ProjectAssignment.assessor_id)
             .outerjoin(ProjectWorker, ProjectWorker.id == ProjectAssignment.worker_id)
             .order_by(work.c.date.desc(), work.c.id).offset(offset).limit(limit))
    return list(db.execute(query).mappings())


@router.get("/{project_id}/work/{work_id}/screenshot")
def work_screenshot(project_id: UUID, work_id: UUID, _: Administrator, db: DB):
    image = db.execute(select(ProjectWork.evidence, ProjectWork.content_type)
                       .join(ProjectAssignment, ProjectAssignment.id == ProjectWork.assignment_id)
                       .where(ProjectAssignment.project_id == project_id, ProjectWork.id == work_id,
                              ProjectWork.evidence.is_not(None))).one_or_none()
    if image is None:
        raise HTTPException(404, "Supporting screenshot not found.")
    return Response(image.evidence, media_type=image.content_type,
                    headers={"Content-Security-Policy": "default-src 'none'; sandbox"})
