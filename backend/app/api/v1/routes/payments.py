from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from openpyxl import Workbook
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import and_, func, literal, or_, select, union_all

from app.api.v1.assessor_export import add_row, add_sheet
from app.core.security import Administrator, DB, Principal, User, require_app_origin
from app.db.models import Account, ActivityLog, AssignmentPayable, Assessor, AuditProject, Invoice, Payment, ProjectAssignment, ProjectWorker
from app.db.payment_balances import (BALANCES, B, OUTSTANDING_STATUSES, PAID_STATUSES, ensure_funds, ensure_reference,
                                     get_payable, lock_assignment, payment_sum)
from app.api.v1.schemas import PaymentView

router = APIRouter(prefix="/payments", tags=["Payment management"])
origin = [Depends(require_app_origin)]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Amount = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2, allow_inf_nan=False)]
PositiveAmount = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2, allow_inf_nan=False)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00]+$")]
Method = Literal["bank_transfer", "upi", "cash", "cheque", "other"]
Status = Literal["paid", "partially_paid", "unpaid", "unconfigured", "outstanding"]


class PayableInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    currency: Currency = "INR"
    total_amount: Amount
    payable_on: date
    reason: ShortText | None = None


class TransactionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: PositiveAmount
    date: date
    reference: ShortText
    payment_method: Method


class PaymentInput(TransactionInput):
    currency: Currency = "INR"


class PreviousTransaction(TransactionInput):
    amount: Amount
    payment_method: Method | None


class Correction(TransactionInput):
    reason: ShortText
    expected: PreviousTransaction | None = None


class VoidInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: ShortText


class BalanceFilters(BaseModel):
    person: UUID | None = None
    project: UUID | None = None
    status: Status | None = None
    start: date | None = None
    end: date | None = None

    def validate_dates(self):
        if self.start and self.end and self.start > self.end:
            raise HTTPException(422, "The end date must be on or after the start date.")


Filters = Annotated[BalanceFilters, Depends()]


def write_audit(db, admin, action, entity_id, **details):
    db.add(ActivityLog(actor_user_id=admin.account.id, entity_type="payment", entity_id=entity_id,
                       action=f"payment.{action}", occurred_at=func.clock_timestamp(), details=details))


def snapshot(payment):
    return {"amount": str(payment.amount), "date": payment.date.isoformat(), "reference": payment.reference,
            "payment_method": payment.payment_method, "status": payment.status}


def balance_query(user: Principal, filters: BalanceFilters):
    filters.validate_dates()
    query = select(BALANCES)
    if user.account.role != "administrator":
        query = query.where(B.assessor_id == user.account.id)
    if filters.person:
        query = query.where(B.person_id == filters.person)
    if filters.project:
        query = query.where(B.project_id == filters.project)
    if filters.status == "outstanding":
        query = query.where(B.outstanding > 0)
    elif filters.status:
        query = query.where(B.status.is_(None) if filters.status == "unconfigured" else B.status == filters.status)
    if filters.start or filters.end:
        payable_dates, payment_dates = [], []
        if filters.start:
            payable_dates.append(B.payable_on >= filters.start)
            payment_dates.append(Payment.date >= filters.start)
        if filters.end:
            payable_dates.append(B.payable_on <= filters.end)
            payment_dates.append(Payment.date <= filters.end)
        in_range = (select(Payment.id).where(Payment.assignment_id == B.assignment_id, Payment.currency == B.currency,
                    func.lower(func.btrim(Payment.status)).in_(PAID_STATUSES), *payment_dates).correlate(BALANCES).exists())
        query = query.where(or_(and_(*payable_dates), in_range))
    return query


def balance_data(row):
    return {**row, **{field: format(row[field], ".2f") if row[field] is not None else None
                      for field in ("payable", "paid", "outstanding")}}


@router.get("/balances")
def balances(user: User, db: DB, filters: Filters, offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100)):
    query = balance_query(user, filters)
    count = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(func.lower(B.person_name), B.project_name, B.currency, B.id).offset(offset).limit(limit)).mappings()
    return {"total": count, "rows": [balance_data(row) for row in rows]}


def people_query():
    assessors = (select(Account.id, Account.full_name.label("name"), Account.login_id.label("login_id"))
                 .join(Assessor, Assessor.user_id == Account.id))
    workers = select(ProjectWorker.id, ProjectWorker.full_name, literal(None))
    return union_all(assessors, workers).subquery()


@router.get("/balance-options")
def balance_options(_: Administrator, db: DB):
    directory = people_query()
    people = db.execute(select(directory).order_by(func.lower(directory.c.name), directory.c.id)).mappings().all()
    projects = db.execute(select(B.project_id.label("id"), B.project_name.label("name"))
                          .where(B.project_id.is_not(None)).distinct().order_by(B.project_name, B.project_id)).mappings().all()
    return {"people": list(people), "projects": list(projects)}


@router.get("/ledger/{person_id}")
def ledger(person_id: UUID, user: User, db: DB, offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100)):
    if user.account.role != "administrator" and user.account.id != person_id:
        raise HTTPException(404, "Payment ledger not found.")
    directory = people_query()
    who = db.execute(select(directory.c.name, directory.c.login_id)
                     .where(directory.c.id == person_id)).mappings().first()
    if who is None:
        raise HTTPException(404, "Payment ledger not found.")
    query = balance_query(user, BalanceFilters(person=person_id))
    filtered = query.subquery()
    sums = db.execute(select(filtered.c.currency, func.sum(filtered.c.payable).label("payable"),
                            func.sum(filtered.c.paid).label("paid"), func.sum(filtered.c.outstanding).label("outstanding"))
                      .where(filtered.c.payable.is_not(None)).group_by(filtered.c.currency)
                      .order_by(filtered.c.currency)).mappings()
    count = db.scalar(select(func.count()).select_from(filtered))
    rows = db.execute(query.order_by(B.project_name, B.currency, B.id).offset(offset).limit(limit)).mappings()
    return {"person": dict(who), "totals": [balance_data(row) for row in sums],
            "rows": [balance_data(row) for row in rows], "total": count}


def transaction_query(user, person=None, assignment=None, currency=None, payment_id=None):
    query = (select(Payment, AuditProject.name)
             .outerjoin(ProjectAssignment, ProjectAssignment.id == Payment.assignment_id)
             .outerjoin(Invoice, Invoice.id == Payment.invoice_id)
             .outerjoin(AuditProject, AuditProject.id == func.coalesce(ProjectAssignment.project_id, Invoice.project_id))
             .where(Payment.amount != Decimal("NaN")))
    if user.account.role != "administrator":
        query = query.where(Payment.assessor_id == user.account.id)
    if person:
        query = query.where(func.coalesce(Payment.assessor_id, Payment.worker_id) == person)
    if assignment:
        query = query.where(Payment.assignment_id == assignment)
    if currency:
        query = query.where(Payment.currency == currency)
    if payment_id:
        query = query.where(Payment.id == payment_id)
    return query.order_by(Payment.date.desc(), Payment.id)


@router.get("/transactions")
def transactions(user: User, db: DB, person: UUID | None = None, assignment: UUID | None = None,
                 currency: Currency | None = None, payment: UUID | None = None, offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100)):
    query = transaction_query(user, person, assignment, currency, payment)
    rows = db.execute(query.offset(offset).limit(limit))
    return [{**PaymentView.model_validate(payment).model_dump(mode="json"), "project_name": name}
            for payment, name in rows if payment.amount.is_finite()]


@router.get("/transactions/{payment_id}/audit")
def corrections(payment_id: UUID, _: Administrator, db: DB):
    rows = db.execute(select(ActivityLog.action, ActivityLog.details, ActivityLog.occurred_at, Account.full_name.label("actor"))
                      .outerjoin(Account, Account.id == ActivityLog.actor_user_id)
                      .where(ActivityLog.entity_type == "payment", ActivityLog.entity_id == payment_id)
                      .order_by(ActivityLog.occurred_at.desc(), ActivityLog.id)).mappings()
    return list(rows)


@router.put("/assignments/{assignment_id}/payable", status_code=204, dependencies=origin)
def set_payable(assignment_id: UUID, payload: PayableInput, admin: Administrator, db: DB):
    lock_assignment(db, assignment_id)
    payable = get_payable(db, assignment_id, payload.currency)
    if payable and payable.total_amount == payload.total_amount and payable.payable_on == payload.payable_on:
        return
    if payable and not payload.reason:
        raise HTTPException(422, "Enter a reason for changing the payable.")
    if payload.total_amount < payment_sum(db, assignment_id, payload.currency):
        raise HTTPException(409, "Total payable cannot be lower than the amount already paid.")
    previous = {"amount": str(payable.total_amount), "date": payable.payable_on.isoformat()} if payable else None
    if payable is None:
        payable = AssignmentPayable(assignment_id=assignment_id, currency=payload.currency)
        db.add(payable)
    payable.total_amount = payload.total_amount
    payable.payable_on = payload.payable_on
    write_audit(db, admin, "payable_updated", assignment_id, previous=previous,
                current={"amount": str(payload.total_amount), "date": payload.payable_on.isoformat()},
                currency=payload.currency, reason=payload.reason)
    db.commit()


@router.post("/assignments/{assignment_id}/transactions", status_code=201, response_model=PaymentView, dependencies=origin)
def record_transaction(assignment_id: UUID, payload: PaymentInput, admin: Administrator, db: DB):
    assignment = lock_assignment(db, assignment_id)
    ensure_reference(db, assignment_id, payload.currency, payload.reference)
    ensure_funds(db, get_payable(db, assignment_id, payload.currency), payload.amount)
    payment = Payment(**payload.model_dump(), assignment_id=assignment_id, assessor_id=assignment.assessor_id,
                      worker_id=assignment.worker_id, status="paid")
    db.add(payment)
    db.flush()
    write_audit(db, admin, "recorded", payment.id, current=snapshot(payment))
    db.commit()
    return payment


def lock_payment(db, payment_id):
    seed = db.get(Payment, payment_id)
    if seed is None:
        raise HTTPException(404, "Payment not found.")
    if seed.assignment_id:
        lock_assignment(db, seed.assignment_id)
    return db.get(Payment, payment_id, populate_existing=True, with_for_update=True)


@router.patch("/transactions/{payment_id}", response_model=PaymentView, dependencies=origin)
def correct_transaction(payment_id: UUID, payload: Correction, admin: Administrator, db: DB):
    payment = lock_payment(db, payment_id)
    if payment.status.strip().lower() not in PAID_STATUSES:
        raise HTTPException(409, "Only recorded payments can be corrected here.")
    values = payload.model_dump(exclude={"reason", "expected"})
    if payload.expected and any(getattr(payment, field) != value for field, value in payload.expected.model_dump().items()):
        raise HTTPException(409, "This payment changed since you opened it. Reload the ledger and try again.")
    if payment.assignment_id:
        ensure_reference(db, payment.assignment_id, payment.currency, payload.reference, exclude=payment.id)
        ensure_funds(db, get_payable(db, payment.assignment_id, payment.currency), payload.amount, exclude=payment.id)
    before = snapshot(payment)
    for name, value in values.items():
        setattr(payment, name, value)
    after = snapshot(payment)
    if before != after:
        write_audit(db, admin, "corrected", payment.id, previous=before, current=after, reason=payload.reason)
    db.commit()
    return payment


@router.post("/transactions/{payment_id}/void", response_model=PaymentView, dependencies=origin)
def void_transaction(payment_id: UUID, payload: VoidInput, admin: Administrator, db: DB):
    payment = lock_payment(db, payment_id)
    if payment.status.strip().lower() not in (*PAID_STATUSES, *OUTSTANDING_STATUSES):
        raise HTTPException(409, "This payment is already voided or inactive.")
    before = snapshot(payment)
    payment.status = "voided"
    write_audit(db, admin, "voided", payment.id, previous=before, current=snapshot(payment), reason=payload.reason)
    db.commit()
    return payment


@router.patch("/{payment_id}/settle", response_model=PaymentView, dependencies=origin)
def settle_payment(payment_id: UUID, admin: Administrator, db: DB):
    payment = lock_payment(db, payment_id)
    if payment.status.strip().lower() not in OUTSTANDING_STATUSES or not payment.amount.is_finite() or payment.amount <= 0:
        raise HTTPException(409, "Only outstanding payments with a positive amount can be marked paid.")
    if payment.assignment_id:
        ensure_funds(db, get_payable(db, payment.assignment_id, payment.currency), payment.amount)
    before = snapshot(payment)
    payment.status = "paid"
    payment.date = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    write_audit(db, admin, "settled", payment.id, previous=before, current=snapshot(payment))
    db.commit()
    return payment


@router.get("/report.xlsx")
def report(admin: Administrator, db: DB, filters: Filters):
    workbook = Workbook(write_only=True)
    sheet = add_sheet(workbook, "Balances", ("Person", "Assessor ID", "Project", "Currency", "Total payable",
                                             "Amount paid", "Outstanding", "Payment date", "Status", "Method", "Reference"))
    query = balance_query(admin, filters)
    labels = {"paid": "Paid", "partially_paid": "Partially Paid", "unpaid": "Unpaid", None: "Payable not set"}
    for row in db.execute(query.order_by(B.person_name, B.project_name, B.id, B.currency)).mappings():
        add_row(sheet, row["person_name"], row["assessor_login_id"], row["project_name"], row["currency"],
                row["payable"], row["paid"], row["outstanding"], row["payment_date"], labels[row["status"]],
                row["payment_method"], row["reference"])
    matched = query.subquery()
    items = add_sheet(workbook, "Transactions", ("Person", "Project", "Date", "Currency", "Amount", "Status", "Method", "Reference"))
    payment_link = (matched.c.id == func.coalesce(Payment.assignment_id, Payment.id)) & (matched.c.currency == Payment.currency)
    txn = (select(Payment, matched.c.person_name, matched.c.project_name).join(matched, payment_link)
           .order_by(Payment.date.desc(), Payment.id))
    if filters.start:
        txn = txn.where(Payment.date >= filters.start)
    if filters.end:
        txn = txn.where(Payment.date <= filters.end)
    for payment, person, project in db.execute(txn):
        if payment.amount.is_finite():
            add_row(items, person, project, payment.date, payment.currency, payment.amount, payment.status,
                    payment.payment_method, payment.reference)
    output = BytesIO()
    workbook.save(output)
    return Response(output.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="payment-report.xlsx"'})
