from typing import Annotated
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import aliased

from app.core.security import Administrator, DB, User
from app.db.models import Account, ActivityLog, AuditProject, Invoice, Payment, ProjectAssignment, Screenshot, Surveillance
from app.db.payment_balances import B, BALANCES

router = APIRouter(prefix="/workspace", tags=["Workspace"])
DUPLICATE_ACTIONS = ("surveillance.duplicate_screenshot", "surveillance.duplicate_ids")
RESULTS_PER_TYPE = 6


@router.get("/search")
def search(user: User, db: DB, q: Annotated[str, Query(min_length=2, max_length=120, pattern=r"^[^\x00]*$")]):
    term = q.strip()
    if len(term) < 2:
        return []
    admin = user.account.role == "administrator"
    account_id = user.account.id
    results = []

    def matches(*fields):
        return or_(*(field.icontains(term, autoescape=True) for field in fields))

    def collect(query, kind, url):
        for row in db.execute(query.limit(RESULTS_PER_TYPE)):
            item_id, title, detail, *args = row
            results.append({"id": item_id, "kind": kind, "title": title, "detail": detail, "href": url(item_id, *args)})

    record_match = or_(matches(Surveillance.zed_id, Surveillance.location, Surveillance.company),
                       Surveillance.zed_id_key == func.pp_zed_id_key(term))
    records = select(Surveillance.id, Surveillance.zed_id, Surveillance.location).where(record_match)
    screenshots = (select(Screenshot.id, Surveillance.zed_id, Surveillance.location)
                   .join(Surveillance, Screenshot.surveillance_id == Surveillance.id)
                   .where(or_(record_match, select(Surveillance.id).where(
                       Surveillance.original_screenshot_id == Screenshot.id, record_match,
                   ).correlate(Screenshot).exists())))
    if not admin:
        records = records.where(Surveillance.assessor_id == account_id)
        screenshots = screenshots.where(Surveillance.assessor_id == account_id)
    collect(records.order_by(Surveillance.date.desc(), Surveillance.id), "Surveillance", lambda id: f"/zed-surveillance/{id}")
    collect(screenshots.order_by(Screenshot.uploaded_at.desc(), Screenshot.id), "Screenshot", lambda id: f"/api/v1/screenshots/{id}")

    projects = select(AuditProject.id, AuditProject.name, AuditProject.client_name).where(
        matches(AuditProject.name, AuditProject.project_code, AuditProject.client_name, AuditProject.project_type))
    if not admin:
        projects = projects.where(select(ProjectAssignment.id).where(ProjectAssignment.project_id == AuditProject.id,
                                                                    ProjectAssignment.assessor_id == account_id).exists())
    collect(projects.order_by(AuditProject.name, AuditProject.id), "Project",
            lambda id: f"/audit-projects/{id}" if admin else "/assessor/projects")

    payments = (select(Payment.id, Payment.reference, B.project_name, Payment.assessor_id, Payment.worker_id)
                .outerjoin(BALANCES, or_(and_(B.assignment_id == Payment.assignment_id, B.currency == Payment.currency),
                                         and_(Payment.assignment_id.is_(None), B.id == Payment.id)))
                .where(matches(Payment.reference, B.person_name, B.project_name)))
    if not admin:
        payments = payments.where(Payment.assessor_id == account_id)
    collect(payments.order_by(Payment.date.desc(), Payment.id), "Payment",
            lambda _, assessor_id, worker_id: f"/payments/ledger/{assessor_id or worker_id}" if admin and (assessor_id or worker_id) else "/payments")
    if admin:
        people = select(Account.id, Account.full_name, Account.login_id).where(
            Account.role == "assessor", matches(Account.full_name, Account.login_id, Account.email))
        collect(people.order_by(Account.full_name, Account.id), "Assessor", lambda id: f"/assessors/{id}")
        accounts = select(Account.id, Account.full_name, Account.login_id).where(
            Account.role == "administrator", matches(Account.full_name, Account.login_id, Account.email))
        collect(accounts.order_by(Account.full_name, Account.id), "Administrator", lambda _: "/settings/accounts")
        invoices = select(Invoice.id, Invoice.invoice_number, Invoice.bill_to).where(matches(Invoice.invoice_number, Invoice.bill_to))
        collect(invoices.order_by(Invoice.issue_date.desc(), Invoice.id), "Invoice", lambda id: f"/bills/{id}")
    return results


@router.get("/notifications")
def notifications(user: User, db: DB):
    admin = user.account.role == "administrator"
    pending = select(func.count(Surveillance.id)).where(Surveillance.verification_status == "pending")
    balances = select(B.currency, func.count(), func.sum(B.outstanding)).where(B.outstanding > 0)
    if not admin:
        pending = pending.where(Surveillance.assessor_id == user.account.id)
        balances = balances.where(B.assessor_id == user.account.id)
    results = []
    if count := db.scalar(pending):
        results.append({"kind": "verification", "count": count, "title": "Pending verification",
                        "href": "/zed-surveillance?verification=pending"})
    for currency, count, total in db.execute(balances.group_by(B.currency).order_by(B.currency)):
        path = "/payments?" + urlencode({"status": "outstanding"}) if admin else "/payments"
        results.append({"kind": "payment", "count": count, "title": "Outstanding payments",
                        "amount": str(total), "currency": currency, "href": path})
    return results


def activity_query():
    actor = aliased(Account)
    return (select(ActivityLog, actor.full_name, actor.login_id)
            .outerjoin(actor, actor.id == ActivityLog.actor_user_id)
            .order_by(ActivityLog.occurred_at.desc(), ActivityLog.id.desc()))


def activity_view(row, admin: bool):
    event, name, login_id = row
    destinations = {"surveillance": "/zed-surveillance", "payment": "/payments"}
    if admin:
        destinations.update({"audit_project": "/audit-projects", "invoice": "/bills", "assessor": "/assessors",
                             "account": "/settings/accounts", "upload": "/workspace/duplicates"})
    href = destinations.get(event.entity_type)
    if href and event.entity_type in {"surveillance", "audit_project", "invoice", "assessor"}:
        href += f"/{event.entity_id}"
    return {"id": event.id, "action": event.action, "occurred_at": event.occurred_at,
            "actor": name if admin else None, "actor_id": login_id if admin else None, "href": href,
            "count": event.details.get("count") if event.action in DUPLICATE_ACTIONS else None,
            "stage": event.details.get("stage") if event.action in DUPLICATE_ACTIONS else None}


@router.get("/activity")
def activity(user: User, db: DB, offset: int = Query(0, ge=0), limit: int = Query(26, ge=1, le=51)):
    query = activity_query()
    admin = user.account.role == "administrator"
    if not admin:
        account_id = user.account.id
        query = query.where(or_(
            ActivityLog.actor_user_id == account_id,
            and_(ActivityLog.entity_type.in_(("assessor", "account")), ActivityLog.entity_id == account_id),
            and_(ActivityLog.entity_type == "surveillance", ActivityLog.entity_id.in_(
                select(Surveillance.id).where(Surveillance.assessor_id == account_id))),
            and_(ActivityLog.entity_type == "payment", ActivityLog.entity_id.in_(
                select(Payment.id).where(Payment.assessor_id == account_id))),
        ))
    return [activity_view(row, admin) for row in db.execute(query.offset(offset).limit(limit))]


@router.get("/duplicates")
def duplicate_log(_: Administrator, db: DB, kind: str | None = Query(None, pattern="^(screenshot|ids)$"),
                  assessor: UUID | None = None, offset: int = Query(0, ge=0), limit: int = Query(26, ge=1, le=51)):
    query = activity_query().where(ActivityLog.action.in_(DUPLICATE_ACTIONS))
    if kind:
        query = query.where(ActivityLog.action == (DUPLICATE_ACTIONS[0] if kind == "screenshot" else DUPLICATE_ACTIONS[1]))
    if assessor:
        query = query.where(ActivityLog.actor_user_id == assessor)
    return [activity_view(row, True) for row in db.execute(query.offset(offset).limit(limit))]
