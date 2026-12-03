from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, StringConstraints
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.v1 import report_data
from app.core.report_workbook import INDIA_TZ, ReportWorkbook, RowLimitExceeded, xlsx_chunks
from app.core.security import DB, User
from app.db.models import Account, Assessor, AuditProject
from app.db.payment_balances import B

router = APIRouter(prefix="/reports", tags=["Reports"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SURVEILLANCE = {"nc": "NC", "full": "Full", "unclassified": "Unclassified", "completed": "Completed", "open": "Open"}
BALANCES = {"paid": "Paid", "partially_paid": "Partially Paid", "unpaid": "Unpaid"}
PROJECTS = {"pending": "Pending", "in_progress": "In Progress", "completed": "Completed", "on_hold": "On Hold", "cancelled": "Cancelled"}
INVOICES = {"paid": "Paid", "unpaid": "Unpaid", "superseded": "Superseded", "draft": "Draft", "void": "Void"}


@dataclass(frozen=True)
class Report:
    name: str
    group: str
    statuses: dict[str, str]
    date_basis: str
    admin_only: bool = False


REPORTS = {
    "daily-surveillance": Report("Daily Surveillance Report", "Surveillance", SURVEILLANCE, "Surveillance date"),
    "monthly-surveillance": Report("Monthly Surveillance Report", "Surveillance", SURVEILLANCE, "Surveillance date"),
    "individual-assessor": Report("Individual Assessor Report", "Surveillance", SURVEILLANCE, "Surveillance date"),
    "all-assessors": Report("All Assessors Report", "Surveillance", SURVEILLANCE, "Surveillance date", True),
    "location-wise": Report("Location-wise Surveillance Report", "Surveillance", SURVEILLANCE, "Surveillance date"),
    "nc-full": Report("NC and Full Status Report", "Surveillance", {key: SURVEILLANCE[key] for key in ("nc", "full")}, "Surveillance date"),
    "audit-projects": Report("Audit Project Report", "Projects and billing", PROJECTS, "Project schedule overlap", True),
    "payment-history": Report("Payment History Report", "Payments", BALANCES, "Transaction date"),
    "outstanding-payments": Report("Outstanding Payment Report", "Payments", {key: BALANCES[key] for key in ("unpaid", "partially_paid")}, "Payable date"),
    "invoices": Report("Invoice Report", "Projects and billing", INVOICES, "Billing date", True),
}


class ReportFilters(BaseModel):
    start: date | None = None
    end: date | None = None
    assessor: UUID | None = None
    location: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300, pattern=r"^[^\x00]*$")] = ""
    status: Annotated[str, StringConstraints(max_length=40, pattern=r"^[a-z_]*$")] = ""
    project: UUID | None = None


def report_catalog(admin):
    return [
        {"id": key, "title": spec.name, "group": spec.group, "date_basis": spec.date_basis,
         "location_label": "Surveillance location" if spec.group == "Surveillance" else "Project location",
         "status_label": "Current balance status" if spec.group == "Payments" else "Status",
         "statuses": spec.statuses}
        for key, spec in REPORTS.items() if admin or not spec.admin_only
    ]


@router.get("/options")
def options(user: User, db: DB):
    admin = user.account.role == "administrator"
    assessor_query = (select(Account.id, Account.full_name, Account.login_id)
                      .join(Assessor, Assessor.user_id == Account.id)
                      .order_by(func.lower(Account.full_name), Account.id))
    project_query = select(AuditProject.id, AuditProject.name, AuditProject.project_code).order_by(AuditProject.name, AuditProject.id)
    if not admin:
        assessor_query = assessor_query.where(Account.id == user.account.id)
        project_query = project_query.where(or_(
            AuditProject.id.in_(report_data.participant_projects(user.account.id)),
            AuditProject.id.in_(select(B.project_id).where(B.assessor_id == user.account.id)),
        ))
    return {"reports": report_catalog(admin), "assessors": list(db.execute(assessor_query).mappings()),
            "projects": list(db.execute(project_query).mappings())}


def filter_header(db, filters, report, key):
    person = None
    if filters.assessor:
        person = db.execute(select(Account.full_name, Account.login_id).join(Assessor, Assessor.user_id == Account.id)
                            .where(Account.id == filters.assessor)).one_or_none()
        if person is None:
            raise HTTPException(404, "Assessor not found.")
    project_name = None
    if filters.project:
        project_name = db.scalar(select(AuditProject.name).where(AuditProject.id == filters.project))
        if project_name is None:
            raise HTTPException(404, "Project not found.")
    assessor = f"{person.full_name} ({person.login_id})" if person else "All"
    location = filters.location or "All"
    status = report.statuses.get(filters.status, "All")
    location_label = "Surveillance location" if report.group == "Surveillance" else "Project location"
    notes = {
        "payment-history": "Balance totals are current. Transaction amounts use the selected dates.",
        "outstanding-payments": "Only currently outstanding balances appear. Dates apply to the payable.",
        "audit-projects": "An assessor filter scopes work and people. Amounts are whole-project budgets.",
        "invoices": "An assessor filter matches invoices linked to that assessor's projects.",
    }
    return (
        f"{report.date_basis} · {filters.start or 'Any start'} to {filters.end or 'Any end'} · Assessor {assessor}",
        f"{location_label} {location} · Status {status} · Project {project_name or 'All'}",
        notes.get(key, ""),
    )


def render_report(db, filters, key, report):
    workbook = ReportWorkbook(report.name, filter_header(db, filters, report, key))
    try:
        if report.group == "Surveillance":
            report_data.surveillance(db, filters, key, workbook)
        elif report.group == "Payments":
            report_data.payments(db, filters, key, workbook)
        elif key == "audit-projects":
            report_data.projects(db, filters, key, workbook)
        else:
            report_data.invoices(db, filters, key, workbook)
        return workbook.save()
    except RowLimitExceeded as error:
        workbook.close()
        raise HTTPException(413, str(error)) from error
    except Exception:
        workbook.close()
        raise


@router.get("/{report_type}.xlsx")
def download(report_type: str, user: User, db: DB, filters: Annotated[ReportFilters, Query()]):
    report = REPORTS.get(report_type)
    if report is None:
        raise HTTPException(404, "Report type not found.")
    admin = user.account.role == "administrator"
    if not admin:
        if report.admin_only or (filters.assessor and filters.assessor != user.account.id):
            raise HTTPException(403, "This report is outside your access.")
        filters.assessor = user.account.id
    if report_type == "individual-assessor" and filters.assessor is None:
        raise HTTPException(422, "Choose an assessor for the individual report.")
    if filters.status and filters.status not in report.statuses:
        raise HTTPException(422, "Select a status supported by this report.")
    if filters.start and filters.end and filters.start > filters.end:
        raise HTTPException(422, "The end date must be on or after the start date.")
    today = datetime.now(INDIA_TZ).date()
    if not (filters.start or filters.end):
        if report_type == "daily-surveillance":
            filters.start = filters.end = today
        elif report_type == "monthly-surveillance":
            filters.start = today.replace(day=1)
            filters.end = today.replace(day=monthrange(today.year, today.month)[1])

    # Use a single snapshot for all sheets. The authentication session is short-lived and separate.
    engine = db.get_bind()
    db.rollback()
    with Session(engine.execution_options(isolation_level="REPEATABLE READ")) as snapshot:
        if not admin and filters.project and not snapshot.scalar(select(AuditProject.id).where(
            AuditProject.id == filters.project,
            or_(AuditProject.id.in_(report_data.participant_projects(filters.assessor)),
                AuditProject.id.in_(select(B.project_id).where(B.assessor_id == filters.assessor))),
        )):
            raise HTTPException(404, "Project not found.")
        stream, size = render_report(snapshot, filters, report_type, report)
    return StreamingResponse(xlsx_chunks(stream), media_type=XLSX, headers={
        "Content-Disposition": f'attachment; filename="pp-associates-{report_type}-{today}.xlsx"',
        "Content-Length": str(size),
    })
