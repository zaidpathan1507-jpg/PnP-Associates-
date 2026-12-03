from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import DateTime, cast, func, select, union_all

from app.db.models import Account, ActivityLog, Assessor, AuditProject, Invoice, Payment, ProjectAssignment, Screenshot, Surveillance

from app.db.payment_balances import B

COMPLETED_STATUSES = ("completed", "full", "full completed", "full_completed", "nc", "non-conformity", "non_conformity")


class Filters(BaseModel):
    start: date | None = None
    end: date | None = None
    project: UUID | None = None
    location: str = ""
    completion: Literal["completed", "open"] | None = None


def date_filter(statement, column, filters: Filters):
    if filters.start:
        statement = statement.where(column >= filters.start)
    if filters.end:
        statement = statement.where(column <= filters.end)
    return statement


def report_records(account_id: UUID, filters: Filters):
    statement = select(Surveillance).where(Surveillance.assessor_id == account_id)
    statement = date_filter(statement, Surveillance.date, filters)
    if filters.project:
        statement = statement.where(Surveillance.assignment_id.in_(select(ProjectAssignment.id).where(
            ProjectAssignment.project_id == filters.project, ProjectAssignment.assessor_id == account_id)))
    if location := filters.location.strip():
        statement = statement.where(Surveillance.location.icontains(location, autoescape=True))
    if filters.completion:
        completed = func.lower(func.btrim(Surveillance.status)).in_(COMPLETED_STATUSES)
        statement = statement.where(completed if filters.completion == "completed" else ~completed)
    return statement


def report_payments(account_id: UUID, filters: Filters):
    statement = date_filter(select(Payment).where(Payment.assessor_id == account_id), Payment.date, filters)
    if filters.project:
        assignment_project = select(ProjectAssignment.id).where(ProjectAssignment.project_id == filters.project)
        invoice_project = select(Invoice.id).where(Invoice.project_id == filters.project)
        statement = statement.where(Payment.assignment_id.in_(assignment_project) | Payment.invoice_id.in_(invoice_project))
    return statement.order_by(Payment.date.desc(), Payment.id)


def report_projects(account_id: UUID):
    return select(AuditProject.id, AuditProject.project_code, AuditProject.name, AuditProject.client_name,
                  ProjectAssignment.status, ProjectAssignment.assigned_at).join_from(
        ProjectAssignment, AuditProject, AuditProject.id == ProjectAssignment.project_id,
    ).where(ProjectAssignment.assessor_id == account_id).order_by(AuditProject.name, AuditProject.id)


def surveillance_counts(db, records):
    rows = records.subquery()
    completed = func.lower(func.btrim(rows.c.completion_status)).in_(COMPLETED_STATUSES)
    return dict(db.execute(select(
        func.count().label("total_zed_ids"), func.count().filter(completed).label("completed_zed_ids"),
        func.count().filter(completed & (rows.c.outcome == "full")).label("full_completed"),
        func.count().filter(rows.c.outcome == "nc").label("nc_count"),
    ).select_from(rows)).mappings().one())


def directory_totals(db, accounts):
    ids = [account.id for account in accounts]
    if not ids:
        return {}
    totals = {id_: {"total_zed_ids": 0, "full_completed": 0, "nc_count": 0,
                    "last_activity": None, "outstanding": []} for id_ in ids}
    completed = func.lower(func.btrim(Surveillance.status)).in_(COMPLETED_STATUSES)
    for row in db.execute(select(Surveillance.assessor_id, func.count().label("total_zed_ids"),
                                 func.count().filter(completed & (Surveillance.outcome == "full")).label("full_completed"),
                                 func.count().filter(Surveillance.outcome == "nc").label("nc_count"))
                          .where(Surveillance.assessor_id.in_(ids)).group_by(Surveillance.assessor_id)).mappings():
        totals[row["assessor_id"]].update({key: row[key] for key in ("total_zed_ids", "full_completed", "nc_count")})
    for row in db.execute(select(B.assessor_id, B.currency, func.sum(B.outstanding).label("amount"))
                          .where(B.assessor_id.in_(ids), B.outstanding > 0)
                          .group_by(B.assessor_id, B.currency).order_by(B.currency)).mappings():
        totals[row["assessor_id"]]["outstanding"].append({"currency": row["currency"], "amount": row["amount"]})
    events = union_all(
        select(Account.id.label("assessor_id"), Account.created_at.label("occurred_at")).where(Account.id.in_(ids)),
        select(ActivityLog.entity_id, ActivityLog.occurred_at).where(ActivityLog.entity_type == "assessor", ActivityLog.entity_id.in_(ids)),
        select(Surveillance.assessor_id, func.coalesce(Surveillance.uploaded_at, func.timezone("Asia/Kolkata", cast(Surveillance.date, DateTime())))).where(Surveillance.assessor_id.in_(ids)),
        select(Surveillance.assessor_id, Screenshot.uploaded_at).join_from(Screenshot, Surveillance, Surveillance.id == Screenshot.surveillance_id).where(Surveillance.assessor_id.in_(ids)),
        select(ProjectAssignment.assessor_id, ProjectAssignment.assigned_at).where(ProjectAssignment.assessor_id.in_(ids)),
        select(Payment.assessor_id, func.timezone("Asia/Kolkata", cast(Payment.date, DateTime()))).where(Payment.assessor_id.in_(ids)),
    ).subquery()
    for id_, last_activity in db.execute(select(events.c.assessor_id, func.max(events.c.occurred_at)).group_by(events.c.assessor_id)):
        totals[id_]["last_activity"] = last_activity
    return totals


def assessor_account_query():
    return select(Account).join(Assessor, Assessor.user_id == Account.id)
