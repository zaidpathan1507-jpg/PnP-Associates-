from datetime import date
from decimal import Decimal
from hashlib import sha256
from json import dumps
from re import sub
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import Sequence, case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from app.core.config import get_settings
from app.core.invoice_document import InvoiceTemplate, load_template, render_invoice
from app.core.security import Administrator, DB, require_app_origin
from app.db.models import Account, ActivityLog, AuditProject, Invoice, InvoiceItem, Payment

router = APIRouter(prefix="/invoices", tags=["Invoices"])
origin = [Depends(require_app_origin)]
NUMBER_SEQUENCE = Sequence("pp_invoice_number_seq")
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00]+$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00]+$")]
Reference = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00]+$")]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=r"^[^\x00]+$")]
Money = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2, allow_inf_nan=False)]
PositiveMoney = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2, allow_inf_nan=False)]
Period = Literal["unpaid", "paid", "superseded", "void", "draft"]


Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300, pattern=r"^[^\x00]+$")]


class LineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: Description
    quantity: Decimal = Field(gt=0, max_digits=12, decimal_places=3, allow_inf_nan=False)
    unit_price: Money


class InvoiceFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bill_to: Name
    issue_date: date
    amount: PositiveMoney | None = None
    service_description: Description | None = None
    items: list[LineItem] | None = Field(default=None, min_length=1, max_length=50)
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] = "INR"
    client_address: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000, pattern=r"^[^\x00]*$")] | None = None
    client_tax_id: Label | None = None
    project_id: UUID | None = None
    project_reference: Annotated[str, StringConstraints(strip_whitespace=True, max_length=250, pattern=r"^[^\x00]*$")] | None = None
    tax_label: Label | None = None
    tax_amount: Money = Decimal("0")
    due_date: date | None = None
    payment_terms: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1500, pattern=r"^[^\x00]*$")] | None = None

    @model_validator(mode="after")
    def validate_bill(self):
        if (self.amount is None) == (self.items is None):
            raise ValueError("Enter an amount or a list of invoice items.")
        if self.items and not any(line.unit_price for line in self.items):
            raise ValueError("An invoice must have a positive amount.")
        if self.due_date and self.due_date < self.issue_date:
            raise ValueError("The due date cannot precede the billing date.")
        if self.tax_amount and not self.tax_label:
            raise ValueError("Label the tax amount.")
        return self

    def lines(self):
        if self.items:
            return [item.model_dump() for item in self.items]
        return [{"description": self.service_description or "Services", "quantity": Decimal(1), "unit_price": self.amount}]


class InvoiceCreate(InvoiceFields):
    request_id: UUID | None = None


class InvoiceCorrection(InvoiceCreate):
    reason: Note


class InvoicePayment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["paid", "unpaid"]
    paid_on: date | None = None
    reference: Reference | None = None
    reason: Note | None = None

    @model_validator(mode="after")
    def validate_receipt(self):
        if self.status == "paid" and self.paid_on is None:
            raise ValueError("Enter the date payment was received.")
        if self.status == "unpaid" and (not self.reason or self.paid_on or self.reference):
            raise ValueError("Provide a reason for reversing the payment status.")
        return self


replacement = aliased(Invoice)
earlier = aliased(Invoice)
subtotal = select(func.coalesce(func.sum(InvoiceItem.line_total), 0)).where(
    InvoiceItem.invoice_id == Invoice.id).correlate(Invoice).scalar_subquery()
invoice_status = case((replacement.id.is_not(None), "superseded"), (Invoice.status == "issued", "unpaid"), else_=Invoice.status)


def base_query():
    return (select(Invoice, subtotal.label("subtotal"), invoice_status.label("payment_status"),
                   replacement.id.label("replacement_id"), replacement.invoice_number.label("replacement_number"),
                   earlier.invoice_number.label("revises_number"))
            .outerjoin(replacement, replacement.revises_invoice_id == Invoice.id)
            .outerjoin(earlier, earlier.id == Invoice.revises_invoice_id))


def summary(row):
    invoice = row.Invoice
    return {
        "id": invoice.id, "invoice_number": invoice.invoice_number, "bill_to": invoice.bill_to,
        "issue_date": invoice.issue_date, "due_date": invoice.due_date, "currency": invoice.currency,
        "status": invoice.status, "payment_status": row.payment_status,
        "total": format(row.subtotal + invoice.tax_amount, ".2f"),
        "replacement_id": row.replacement_id, "replacement_number": row.replacement_number,
        "revises_invoice_id": invoice.revises_invoice_id, "revises_number": row.revises_number,
    }


def line_rows(db, invoice_id):
    items = db.scalars(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice_id).order_by(InvoiceItem.line_number))
    return [{"line_number": item.line_number, "description": item.description, "quantity": str(item.quantity),
             "unit_price": str(item.unit_price), "line_total": str(item.line_total)} for item in items]


def read_invoice(db, invoice_id):
    row = db.execute(base_query().where(Invoice.id == invoice_id)).one_or_none()
    if row is None:
        raise HTTPException(404, "Invoice not found.")
    return row


def details(db, invoice_id):
    row = read_invoice(db, invoice_id)
    invoice = row.Invoice
    return {**summary(row), "subtotal": format(row.subtotal, ".2f"), "items": line_rows(db, invoice_id),
            "client_address": invoice.client_address, "client_tax_id": invoice.client_tax_id,
            "tax_label": invoice.tax_label, "tax_amount": str(invoice.tax_amount), "project_id": invoice.project_id,
            "project_reference": invoice.project_reference, "payment_terms": invoice.payment_terms,
            "correction_reason": invoice.correction_reason, "paid_on": invoice.paid_on,
            "payment_reference": invoice.payment_reference}


def template_for(original=None):
    if original is not None:
        return InvoiceTemplate.model_validate(original.template_snapshot or {})
    try:
        return load_template(get_settings().invoice_template_path)
    except (OSError, ValueError) as error:
        raise HTTPException(503, "The configured invoice template could not be loaded.") from error


def prepared_fields(db, payload, original=None):
    fields = payload.model_dump(exclude={"amount", "items", "service_description", "request_id", "reason"})
    if payload.project_id:
        project = db.get(AuditProject, payload.project_id)
        if project is None:
            raise HTTPException(422, "The selected project no longer exists.")
        if not payload.project_reference:
            fields["project_reference"] = (project.project_code + " / " + project.name)[:250]
    if original is not None and payload.currency != original.currency:
        raise HTTPException(422, "A correction must use the original invoice currency.")
    return fields


def read_or_lock(db, invoice_id, *, lock=False):
    invoice = db.get(Invoice, invoice_id, with_for_update={"key_share": True} if lock else None)
    if invoice is None:
        raise HTTPException(404, "Invoice not found.")
    return invoice


def pdf_response(content, *, filename, download=False):
    return Response(content, media_type="application/pdf",
                    headers={"Content-Disposition": f'{ "attachment" if download else "inline" }; filename="{filename}"'})


@router.post("/preview.pdf", dependencies=origin)
def invoice_preview(payload: InvoiceFields, _: Administrator, db: DB, revises: UUID | None = None):
    original = read_or_lock(db, revises) if revises else None
    fields = prepared_fields(db, payload, original)
    if original:
        fields["revises_number"] = original.invoice_number
    return pdf_response(render_invoice(template_for(original), fields, payload.lines(), preview=True), filename="invoice-preview.pdf")

def request_digest(payload, original_id):
    document = payload.model_dump(mode="json", exclude={"request_id"})
    document["revises"] = str(original_id) if original_id else None
    return sha256(dumps(document, sort_keys=True).encode()).hexdigest()


def retry_invoice(db, request_id, digest):
    if request_id is None:
        return None
    existing = db.execute(select(Invoice.id, Invoice.request_digest).where(Invoice.request_id == request_id)).one_or_none()
    if existing is None:
        return None
    if existing.request_digest != digest:
        raise HTTPException(409, "This invoice request was already used with different details.")
    return details(db, existing.id)


def activity(db, admin, action, invoice_id, **metadata):
    db.add(ActivityLog(actor_user_id=admin.account.id, entity_type="invoice", entity_id=invoice_id,
                       action="invoice." + action, occurred_at=func.clock_timestamp(), details=metadata))


def issue_invoice(db, admin, payload, revises=None):
    digest = request_digest(payload, revises)
    if (prior := retry_invoice(db, payload.request_id, digest)) is not None:
        return prior
    original = read_or_lock(db, revises, lock=True) if revises else None
    if original:
        if (prior := retry_invoice(db, payload.request_id, digest)) is not None:
            return prior
        if original.status != "issued":
            raise HTTPException(409, "Only current unpaid invoices can be corrected.")
        if db.scalar(select(Payment.id).where(Payment.invoice_id == original.id).limit(1)):
            raise HTTPException(409, "This invoice has linked payment records. Resolve those links before issuing a correction.")
    values = prepared_fields(db, payload, original)
    items = payload.lines()
    template = template_for(original)
    number = f"PPA-{db.scalar(select(NUMBER_SEQUENCE.next_value())):06d}"
    data = {**values, "invoice_number": number}
    if original:
        data["revises_number"] = original.invoice_number
    invoice = Invoice(**values, invoice_number=number, status="issued", template_snapshot=template.model_dump(mode="json"),
                      document_pdf=render_invoice(template, data, items),
                      request_id=payload.request_id, request_digest=digest if payload.request_id else None,
                      revises_invoice_id=revises, correction_reason=payload.reason if original else None)
    try:
        db.add(invoice)
        db.flush()
        db.add_all(InvoiceItem(invoice_id=invoice.id, line_number=index, **item) for index, item in enumerate(items, start=1))
        activity(db, admin, "created" if not original else "correction_issued", invoice.id,
                 invoice_number=number, original_id=str(revises) if revises else None, reason=invoice.correction_reason)
        if original:
            original.status = "void"
            activity(db, admin, "superseded", original.id, previous_status="unpaid", new_status="superseded",
                     replacement_id=str(invoice.id), reason=invoice.correction_reason)
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if (prior := retry_invoice(db, payload.request_id, digest)) is not None:
            return prior
        if getattr(getattr(error.orig, "diag", None), "constraint_name", None) == "invoices_revises_invoice_id_key":
            raise HTTPException(409, "This invoice already has a correction.") from error
        raise
    return details(db, invoice.id)


@router.post("", status_code=201, dependencies=origin)
def create_invoice(payload: InvoiceCreate, admin: Administrator, db: DB):
    return issue_invoice(db, admin, payload)


@router.post("/{invoice_id}/corrections", status_code=201, dependencies=origin)
def correct_invoice(invoice_id: UUID, payload: InvoiceCorrection, admin: Administrator, db: DB):
    return issue_invoice(db, admin, payload, invoice_id)


@router.get("")
def invoices(_: Administrator, db: DB, search: str = Query("", max_length=200, pattern=r"^[^\x00]*$"),
             start: date | None = None, end: date | None = None, min_amount: Money | None = None,
             max_amount: Money | None = None, payment_status: Period | None = None,
             offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100)):
    if start and end and end < start:
        raise HTTPException(422, "The end date cannot precede the start date.")
    if min_amount is not None and max_amount is not None and max_amount < min_amount:
        raise HTTPException(422, "The maximum amount cannot be below the minimum amount.")
    query = base_query()
    if term := search.strip():
        query = query.where(Invoice.bill_to.icontains(term, autoescape=True) | Invoice.invoice_number.icontains(term, autoescape=True))
    if start:
        query = query.where(Invoice.issue_date >= start)
    if end:
        query = query.where(Invoice.issue_date <= end)
    if min_amount is not None:
        query = query.where(subtotal + Invoice.tax_amount >= min_amount)
    if max_amount is not None:
        query = query.where(subtotal + Invoice.tax_amount <= max_amount)
    if payment_status:
        query = query.where(invoice_status == payment_status)
    rows = db.execute(query.order_by(Invoice.issue_date.desc(), Invoice.invoice_number.desc(), Invoice.id).offset(offset).limit(limit))
    return [summary(row) for row in rows]


@router.get("/{invoice_id}")
def invoice_detail(invoice_id: UUID, _: Administrator, db: DB):
    return details(db, invoice_id)


@router.get("/{invoice_id}/document.pdf")
def invoice_pdf(invoice_id: UUID, _: Administrator, db: DB, download: bool = False):
    invoice = read_or_lock(db, invoice_id)
    document = invoice.document_pdf
    if document is None:
        values = details(db, invoice_id)
        document = render_invoice(InvoiceTemplate(), values, values["items"])
    filename = sub(r"[^A-Za-z0-9._-]", "-", invoice.invoice_number).strip(".-") or "invoice"
    return pdf_response(document, filename=filename + ".pdf", download=download)


@router.patch("/{invoice_id}/payment", dependencies=origin)
def update_payment(invoice_id: UUID, payload: InvoicePayment, admin: Administrator, db: DB):
    invoice = read_or_lock(db, invoice_id, lock=True)
    previous = "unpaid" if invoice.status == "issued" else invoice.status
    if previous == payload.status:
        return details(db, invoice_id)
    if previous not in {"paid", "unpaid"}:
        raise HTTPException(409, "Payment status can only be updated for current invoices.")
    if payload.paid_on and payload.paid_on < invoice.issue_date:
        raise HTTPException(422, "The receipt date cannot precede the billing date.")
    activity(db, admin, "payment_updated", invoice.id, previous_status=previous, new_status=payload.status,
             previous_paid_on=invoice.paid_on.isoformat() if invoice.paid_on else None,
             previous_reference=invoice.payment_reference,
             paid_on=payload.paid_on.isoformat() if payload.paid_on else None,
             reference=payload.reference, reason=payload.reason)
    invoice.status = "paid" if payload.status == "paid" else "issued"
    invoice.paid_on = payload.paid_on
    invoice.payment_reference = payload.reference
    db.commit()
    return details(db, invoice_id)


@router.get("/{invoice_id}/history")
def history(invoice_id: UUID, _: Administrator, db: DB):
    read_or_lock(db, invoice_id)
    records = db.execute(select(ActivityLog.action, ActivityLog.occurred_at, ActivityLog.details, Account.full_name.label("actor"))
                         .outerjoin(Account, Account.id == ActivityLog.actor_user_id)
                         .where(ActivityLog.entity_type == "invoice", ActivityLog.entity_id == invoice_id)
                         .order_by(ActivityLog.occurred_at.desc(), ActivityLog.id)).mappings()
    return list(records)

