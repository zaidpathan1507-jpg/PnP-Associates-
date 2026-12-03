from datetime import date as DateValue
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint, Computed, DateTime, ForeignKey, ForeignKeyConstraint,
    Index, LargeBinary, Numeric, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Account(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('administrator', 'assessor')", name="users_role_check"),
        CheckConstraint("NOT registration_pending OR (role = 'assessor' AND NOT active)", name="ck_users_pending_assessor"),
        UniqueConstraint("id", "role", name="uq_users_id_role"),
        Index("ix_users_role", "role"),
        Index("ix_users_created_at", "created_at"),
        Index("uq_users_pending_email", text("lower(email)"), unique=True, postgresql_where=text("registration_pending")),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    login_id: Mapped[str] = mapped_column(String(64), unique=True)
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(24))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16))
    active: Mapped[bool] = mapped_column(default=True)
    registration_pending: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Assessor(Base):
    __tablename__ = "assessors"
    __table_args__ = (
        CheckConstraint("user_role = 'assessor'", name="ck_assessors_role"),
        ForeignKeyConstraint(["user_id", "user_role"], ["users.id", "users.role"],
                             name="fk_assessors_user_role", ondelete="RESTRICT", onupdate="RESTRICT"),
    )

    user_id: Mapped[UUID] = mapped_column(primary_key=True)
    user_role: Mapped[str] = mapped_column(String(16), server_default="assessor")


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    account_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class LoginLimit(Base):
    __tablename__ = "login_limits"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    window: Mapped[int]
    attempts: Mapped[int]


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class AuditProject(Base):
    __tablename__ = "audit_projects"
    __table_args__ = (
        CheckConstraint("status IN ('planned', 'active', 'completed', 'on_hold', 'cancelled')", name="ck_projects_status"),
        CheckConstraint("(payment_rate >= 0 AND payment_rate <> 'NaN'::numeric) AND (total_amount >= 0 AND total_amount <> 'NaN'::numeric)", name="ck_project_amounts"),
        CheckConstraint("target_units > 0", name="ck_project_target"),
        CheckConstraint("end_date >= start_date", name="ck_projects_dates"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_code: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    client_name: Mapped[str] = mapped_column(String(200))
    location: Mapped[str | None] = mapped_column(String(300))
    start_date: Mapped[DateValue | None]
    end_date: Mapped[DateValue | None]
    status: Mapped[str] = mapped_column(String(16), server_default="planned", index=True)
    project_type: Mapped[str] = mapped_column(String(120), server_default="General audit")
    description: Mapped[str | None] = mapped_column(Text)
    payment_rate: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    total_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    target_units: Mapped[int | None]


class ProjectWorker(Base):
    __tablename__ = "project_workers"
    __table_args__ = (CheckConstraint("length(btrim(full_name)) > 0", name="ck_project_worker_name"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    full_name: Mapped[str] = mapped_column(String(120))


class ProjectAssignment(Base):
    __tablename__ = "project_assignments"
    __table_args__ = (
        UniqueConstraint("project_id", "assessor_id", name="uq_assignment_project_assessor"),
        UniqueConstraint("id", "assessor_id", name="uq_assignment_id_assessor"),
        UniqueConstraint("project_id", "worker_id", name="uq_assignment_project_worker"),
        UniqueConstraint("id", "worker_id", name="uq_assignment_id_worker"),
        CheckConstraint("num_nonnulls(assessor_id, worker_id) = 1", name="ck_project_assignment_person"),
        CheckConstraint("status IN ('assigned', 'in_progress', 'completed', 'cancelled')", name="ck_assignments_status"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(ForeignKey("audit_projects.id", ondelete="RESTRICT", onupdate="RESTRICT"))
    assessor_id: Mapped[UUID | None] = mapped_column(ForeignKey("assessors.user_id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True)
    worker_id: Mapped[UUID | None] = mapped_column(ForeignKey("project_workers.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    status: Mapped[str] = mapped_column(String(16), server_default="assigned")


class ProjectWork(Base):
    __tablename__ = "project_work"
    __table_args__ = (
        CheckConstraint("units > 0", name="ck_work_units"),
        CheckConstraint("(evidence IS NULL AND content_type IS NULL) OR "
                        "(evidence IS NOT NULL AND content_type IS NOT NULL AND content_type IN ('image/png', 'image/jpeg', 'image/webp') "
                        "AND octet_length(evidence) BETWEEN 1 AND 5242880)", name="ck_work_evidence"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    assignment_id: Mapped[UUID] = mapped_column(ForeignKey("project_assignments.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    completed_on: Mapped[DateValue]
    units: Mapped[int]
    evidence: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    content_type: Mapped[str | None] = mapped_column(String(32))


class Surveillance(Base):
    __tablename__ = "surveillance_records"
    __table_args__ = (
        CheckConstraint("length(btrim(zed_id)) > 0", name="ck_surveillance_zed_id"),
        CheckConstraint("length(btrim(completion_status)) > 0", name="ck_surveillance_completion"),
        CheckConstraint("ocr_confidence BETWEEN 0 AND 1", name="ck_surveillance_confidence"),
        CheckConstraint("verification_status IN ('pending', 'verified', 'rejected')", name="ck_surveillance_verification"),
        CheckConstraint("outcome IN ('full', 'nc')", name="ck_surveillance_outcome"),
        ForeignKeyConstraint(["assignment_id", "assessor_id"], ["project_assignments.id", "project_assignments.assessor_id"],
                             name="fk_surveillance_assignment_assessor", ondelete="RESTRICT", onupdate="RESTRICT"),
        ForeignKeyConstraint(["id", "original_screenshot_id"], ["surveillance_screenshot_links.record_id", "surveillance_screenshot_links.screenshot_id"],
                             name="fk_surveillance_original_screenshot", use_alter=True, ondelete="RESTRICT", onupdate="RESTRICT"),
        Index("uq_surveillance_zed_id_normalized", "zed_id_key", unique=True),
        Index("ix_surveillance_owner_date", "assessor_id", text("surveillance_date DESC"), "id"),
        Index("ix_surveillance_date", text("surveillance_date DESC"), "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    assessor_id: Mapped[UUID] = mapped_column(ForeignKey("assessors.user_id", ondelete="RESTRICT", onupdate="RESTRICT"))
    assignment_id: Mapped[UUID | None] = mapped_column(index=True)
    zed_id: Mapped[str] = mapped_column(String(120))
    zed_id_key: Mapped[str] = mapped_column(Text, Computed("pp_zed_id_key(zed_id)", persisted=True))
    company: Mapped[str | None] = mapped_column(String(200))
    location: Mapped[str | None] = mapped_column(String(300))
    date: Mapped[DateValue] = mapped_column("surveillance_date")
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())
    status: Mapped[str] = mapped_column("completion_status", String(40), server_default="pending")
    original_screenshot_id: Mapped[UUID | None]
    ocr_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    verification_status: Mapped[str] = mapped_column(String(16), server_default="pending", index=True)
    outcome: Mapped[str | None] = mapped_column(String(4))


class Screenshot(Base):
    __tablename__ = "uploaded_screenshots"
    __table_args__ = (
        CheckConstraint("content_type IN ('image/png', 'image/jpeg', 'image/webp')", name="ck_screenshots_content_type"),
        CheckConstraint("octet_length(content) > 0", name="ck_screenshots_content"),
        UniqueConstraint("surveillance_id", "id", name="uq_screenshots_record_id"),
        Index("ix_screenshots_uploaded_at", text("uploaded_at DESC"), "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    surveillance_id: Mapped[UUID] = mapped_column(ForeignKey("surveillance_records.id", ondelete="RESTRICT", onupdate="RESTRICT"))
    uploaded_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True)
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), server_default=func.now())
    content_type: Mapped[str] = mapped_column(String(32))
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    sha256_hash: Mapped[str] = mapped_column(String(64), Computed("encode(sha256(content), 'hex')", persisted=True), unique=True)


class SurveillanceScreenshot(Base):
    __tablename__ = "surveillance_screenshot_links"

    record_id: Mapped[UUID] = mapped_column(ForeignKey("surveillance_records.id", ondelete="RESTRICT", onupdate="RESTRICT"), primary_key=True)
    screenshot_id: Mapped[UUID] = mapped_column(ForeignKey("uploaded_screenshots.id", ondelete="RESTRICT", onupdate="RESTRICT"), primary_key=True, index=True)


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint("id", "currency", name="uq_invoices_id_currency"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_invoices_currency"),
        CheckConstraint("status IN ('draft', 'issued', 'paid', 'void')", name="ck_invoices_status"),
        CheckConstraint("due_date >= issue_date", name="ck_invoices_dates"),
        CheckConstraint("tax_amount >= 0 AND tax_amount <> 'NaN'::numeric AND (tax_amount = 0 OR tax_label IS NOT NULL)", name="ck_invoice_tax"),
        CheckConstraint("(request_id IS NULL) = (request_digest IS NULL)", name="ck_invoice_request"),
        CheckConstraint("(revises_invoice_id IS NULL) = (correction_reason IS NULL)", name="ck_invoice_revision"),
        CheckConstraint("(template_snapshot IS NULL) = (document_pdf IS NULL)", name="ck_invoice_document"),
        Index("ix_invoices_issue_date", text("issue_date DESC"), "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    invoice_number: Mapped[str] = mapped_column(String(64), unique=True)
    project_id: Mapped[UUID | None] = mapped_column(ForeignKey("audit_projects.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True)
    bill_to: Mapped[str] = mapped_column(String(200))
    client_address: Mapped[str | None] = mapped_column(Text)
    client_tax_id: Mapped[str | None] = mapped_column(String(100))
    project_reference: Mapped[str | None] = mapped_column(String(250))
    tax_label: Mapped[str | None] = mapped_column(String(100))
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), server_default=text("0"))
    payment_terms: Mapped[str | None] = mapped_column(Text)
    template_snapshot: Mapped[dict | None] = mapped_column(JSONB, deferred=True)
    document_pdf: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    request_id: Mapped[UUID | None] = mapped_column(unique=True)
    request_digest: Mapped[str | None] = mapped_column(String(64))
    revises_invoice_id: Mapped[UUID | None] = mapped_column(ForeignKey("invoices.id", ondelete="RESTRICT"), unique=True)
    correction_reason: Mapped[str | None] = mapped_column(String(500))
    paid_on: Mapped[DateValue | None]
    payment_reference: Mapped[str | None] = mapped_column(String(120))
    currency: Mapped[str] = mapped_column(String(3), server_default="INR")
    issue_date: Mapped[DateValue]
    due_date: Mapped[DateValue | None]
    status: Mapped[str] = mapped_column(String(16), server_default="draft")


class InvoiceItem(Base):
    __tablename__ = "invoice_items"
    __table_args__ = (
        UniqueConstraint("invoice_id", "line_number", name="uq_invoice_items_line"),
        CheckConstraint("line_number > 0 AND quantity > 0 AND unit_price >= 0", name="ck_invoice_items_amounts"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    invoice_id: Mapped[UUID] = mapped_column(ForeignKey("invoices.id", ondelete="RESTRICT", onupdate="RESTRICT"))
    surveillance_id: Mapped[UUID | None] = mapped_column(ForeignKey("surveillance_records.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True)
    line_number: Mapped[int]
    description: Mapped[str] = mapped_column(String(300))
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    line_total: Mapped[Decimal] = mapped_column(Numeric(24, 2), Computed("round(quantity * unit_price, 2)", persisted=True))


class AssignmentPayable(Base):
    __tablename__ = "assignment_payables"
    __table_args__ = (
        CheckConstraint("total_amount >= 0 AND total_amount < 'Infinity'::numeric AND scale(total_amount) <= 2",
                        name="ck_payable_amount"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_payable_currency"),
    )

    assignment_id: Mapped[UUID] = mapped_column(ForeignKey("project_assignments.id", ondelete="RESTRICT"), primary_key=True)
    currency: Mapped[str] = mapped_column(String(3), primary_key=True)
    total_amount: Mapped[Decimal] = mapped_column(Numeric())
    payable_on: Mapped[DateValue]


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount >= 0", name="ck_payments_amount"),
        CheckConstraint("payment_method IN ('bank_transfer','upi','cash','cheque','other')", name="ck_payment_method"),
        CheckConstraint("num_nonnulls(assessor_id, worker_id) = 1 AND (worker_id IS NULL OR assignment_id IS NOT NULL)", name="ck_payment_person"),
        ForeignKeyConstraint(["assignment_id", "worker_id"], ["project_assignments.id", "project_assignments.worker_id"],
                             name="fk_payment_assignment_worker", ondelete="RESTRICT", onupdate="RESTRICT"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_payments_currency"),
        ForeignKeyConstraint(["assignment_id", "assessor_id"], ["project_assignments.id", "project_assignments.assessor_id"],
                             name="fk_payments_assignment_owner", ondelete="RESTRICT", onupdate="RESTRICT"),
        ForeignKeyConstraint(["invoice_id", "currency"], ["invoices.id", "invoices.currency"],
                             name="fk_payments_invoice_currency", ondelete="RESTRICT", onupdate="RESTRICT"),
        Index("ix_payments_owner_date", "assessor_id", text("date DESC"), "id"),
        Index("ix_payments_date", text("date DESC"), "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    assessor_id: Mapped[UUID | None] = mapped_column(ForeignKey("assessors.user_id", ondelete="RESTRICT", onupdate="RESTRICT"))
    worker_id: Mapped[UUID | None] = mapped_column(ForeignKey("project_workers.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True)
    assignment_id: Mapped[UUID | None] = mapped_column(index=True)
    invoice_id: Mapped[UUID | None] = mapped_column(index=True)
    reference: Mapped[str] = mapped_column(String(120))
    payment_method: Mapped[str | None] = mapped_column(String(20))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3), server_default="INR")
    date: Mapped[DateValue]
    status: Mapped[str] = mapped_column(String(40))


class ActivityLog(Base):
    __tablename__ = "activity_logs"
    __table_args__ = (
        Index("ix_activity_target", "entity_type", "entity_id"),
        Index("ix_activity_time", text("occurred_at DESC"), "id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    actor_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT", onupdate="RESTRICT"), index=True)
    action: Mapped[str] = mapped_column(String(64))
    entity_type: Mapped[str] = mapped_column(String(64))
    entity_id: Mapped[UUID]
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    details: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    description: Mapped[str | None] = mapped_column(Text)
