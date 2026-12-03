from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Date, Numeric, String, Uuid, column, func, select, table

from app.db.models import AssignmentPayable, Payment, ProjectAssignment

PAID_STATUSES = ("paid", "settled", "completed")
OUTSTANDING_STATUSES = ("unpaid", "outstanding", "pending", "due", "overdue")
BALANCES = table("payment_balances",
    *(column(name, Uuid) for name in ("id", "assignment_id", "assessor_id", "worker_id", "person_id", "project_id")),
    *(column(name, String) for name in ("person_name", "assessor_login_id", "project_name", "currency", "payment_method", "reference", "status")),
    *(column(name, Numeric) for name in ("payable", "paid", "outstanding")),
    column("payable_on", Date), column("payment_date", Date),
)
B = BALANCES.c


def lock_assignment(db, assignment_id: UUID, project_id: UUID | None = None):
    query = select(ProjectAssignment).where(ProjectAssignment.id == assignment_id)
    if project_id is not None:
        query = query.where(ProjectAssignment.project_id == project_id)
    assignment = db.scalar(query.with_for_update(key_share=True))
    if assignment is None:
        raise HTTPException(422, "Choose a person assigned to this project." if project_id else "Assignment not found.")
    return assignment


def payment_sum(db, assignment_id, currency, statuses=PAID_STATUSES, exclude=None):
    query = select(func.coalesce(func.sum(Payment.amount), 0)).where(
        Payment.assignment_id == assignment_id, Payment.currency == currency,
        func.lower(func.btrim(Payment.status)).in_(statuses), Payment.amount != Decimal("NaN")
    )
    if exclude is not None:
        query = query.where(Payment.id != exclude)
    return db.scalar(query)


def ensure_funds(db, payable, amount, *, exclude=None, statuses=PAID_STATUSES):
    if not payable:
        raise HTTPException(422, "Set the total payable before recording a payment.")
    committed = payment_sum(db, payable.assignment_id, payable.currency, statuses=statuses, exclude=exclude)
    if amount > payable.total_amount - committed:
        raise HTTPException(409, "The payment exceeds the remaining outstanding balance.")


def ensure_reference(db, assignment_id, currency, reference, exclude=None):
    query = select(Payment.id).where(Payment.assignment_id == assignment_id, Payment.currency == currency,
                                     func.lower(func.btrim(Payment.reference)) == reference.lower())
    if exclude is not None:
        query = query.where(Payment.id != exclude)
    if db.scalar(query.limit(1)) is not None:
        raise HTTPException(409, "This transaction reference is already recorded for the assignment.")


def get_payable(db, assignment_id, currency):
    return db.get(AssignmentPayable, (assignment_id, currency))
