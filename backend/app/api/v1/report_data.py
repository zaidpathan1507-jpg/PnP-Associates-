from collections import defaultdict
from decimal import Decimal

from sqlalchemy import func, or_, select

from app.api.v1.routes.invoices import base_query as invoice_query, invoice_status
from app.api.v1.routes.projects import STATUS_FROM_DB, STATUS_TO_DB
from app.db.assessor_reports import COMPLETED_STATUSES
from app.db.models import Account, AuditProject, Invoice, Payment, ProjectAssignment, ProjectWorker, ProjectWork, Surveillance
from app.db.payment_balances import B, BALANCES

SURVEILLANCE_COLUMNS = (
    ("Assessor ID", 19), ("Assessor name", 27), ("ZED ID", 23), ("Location", 27),
    ("Surveillance date", 21), ("Completion status", 22), ("Outcome", 17), ("Project", 28),
)
BALANCE_COLUMNS = (
    ("Individual name", 28), ("Assessor ID", 19), ("Project", 28), ("Currency", 13),
    ("Total payable", 17), ("Amount paid", 17), ("Outstanding amount", 21),
    ("Payable date", 18), ("Latest payment", 20), ("Balance status", 20),
)


def title(value):
    if value == "nc":
        return "NC"
    return value.replace("_", " ").title() if value else None


def date_conditions(column, filters):
    parts = []
    if filters.start:
        parts.append(column >= filters.start)
    if filters.end:
        parts.append(column <= filters.end)
    return parts


def participant_projects(assessor_id):
    return select(ProjectAssignment.project_id).where(ProjectAssignment.assessor_id == assessor_id)


def apply_scope(query, filters, *, assessor=None, project=None, location=None):
    if filters.assessor and assessor is not None:
        query = query.where(assessor == filters.assessor)
    if filters.project and project is not None:
        query = query.where(project == filters.project)
    if filters.location and location is not None:
        query = query.where(location.icontains(filters.location, autoescape=True))
    return query


def surveillance(db, filters, key, workbook):
    groups = {
        "daily-surveillance": ("Surveillance date", lambda row: row.date),
        "monthly-surveillance": ("Month", lambda row: row.date.strftime("%Y-%m")),
        "individual-assessor": ("Assessor", lambda row: f"{row.full_name} ({row.login_id})"),
        "all-assessors": ("Assessor", lambda row: f"{row.full_name} ({row.login_id})"),
        "location-wise": ("Location", lambda row: (row.location or "Unspecified location").casefold()),
        "nc-full": ("Outcome", lambda row: title(row.outcome)),
    }
    grouping, group_key = groups[key]
    summary = workbook.sheet("Summary", ((grouping, 34), ("Records", 13), ("Completed", 15),
                                        ("NC", 13), ("Full", 13), ("Unclassified", 17)))
    detail = workbook.sheet("Surveillance", SURVEILLANCE_COLUMNS)
    query = (select(Account.login_id, Account.full_name, Surveillance.zed_id, Surveillance.location,
                    Surveillance.date, Surveillance.status, Surveillance.outcome, AuditProject.name.label("project"))
             .join_from(Surveillance, Account, Account.id == Surveillance.assessor_id)
             .outerjoin(ProjectAssignment, ProjectAssignment.id == Surveillance.assignment_id)
             .outerjoin(AuditProject, AuditProject.id == ProjectAssignment.project_id)
             .where(*date_conditions(Surveillance.date, filters)))
    query = apply_scope(query, filters, assessor=Surveillance.assessor_id, project=AuditProject.id, location=Surveillance.location)
    if key == "nc-full":
        query = query.where(Surveillance.outcome.in_(("nc", "full")))
    if filters.status in ("nc", "full"):
        query = query.where(Surveillance.outcome == filters.status)
    elif filters.status == "unclassified":
        query = query.where(Surveillance.outcome.is_(None))
    elif filters.status:
        completed = func.lower(func.btrim(Surveillance.status)).in_(COMPLETED_STATUSES)
        query = query.where(completed if filters.status == "completed" else ~completed)

    tallies = defaultdict(lambda: [0, 0, 0, 0, 0])
    labels = {}
    for row in db.execute(query.order_by(Surveillance.date, Account.login_id, Surveillance.zed_id_key, Surveillance.id)
                          .execution_options(yield_per=1000)):
        detail.row(row.login_id, row.full_name, row.zed_id, row.location, row.date, title(row.status),
                   title(row.outcome) or "Unclassified", row.project)
        bucket = group_key(row)
        if key == "location-wise" and bucket not in labels:
            labels[bucket] = row.location or "Unspecified location"
        counts = tallies[bucket]
        counts[0] += 1
        counts[1] += row.status.lower().strip() in COMPLETED_STATUSES
        counts[2] += row.outcome == "nc"
        counts[3] += row.outcome == "full"
        counts[4] += row.outcome is None
    for bucket, counts in sorted(tallies.items()):
        summary.row(labels.get(bucket, bucket), *counts)
    summary.finish(("Total", *(sum(values[i] for values in tallies.values()) for i in range(5))))
    detail.finish()
    return detail.count


def balances_query(filters, outstanding):
    query = (select(BALANCES).select_from(BALANCES.outerjoin(AuditProject, AuditProject.id == B.project_id))
             .where(B.payable.is_not(None)))
    query = apply_scope(query, filters, assessor=B.assessor_id, project=B.project_id, location=AuditProject.location)
    if filters.status:
        query = query.where(B.status == filters.status)
    if outstanding:
        return query.where(B.outstanding > 0, *date_conditions(B.payable_on, filters))
    transaction_match = (select(Payment.id).where(
        (Payment.assignment_id == B.assignment_id) | (B.assignment_id.is_(None) & (Payment.id == B.id)),
        Payment.currency == B.currency, Payment.amount != Decimal("NaN"), *date_conditions(Payment.date, filters),
    ).correlate(BALANCES).exists())
    return query.where(transaction_match)


def payment_transactions(filters):
    project_key = func.coalesce(ProjectAssignment.project_id, Invoice.project_id)
    query = (select(Payment, func.coalesce(Account.full_name, ProjectWorker.full_name).label("person"),
                    Account.login_id, AuditProject.name.label("project"))
             .outerjoin(Account, Account.id == Payment.assessor_id)
             .outerjoin(ProjectWorker, ProjectWorker.id == Payment.worker_id)
             .outerjoin(ProjectAssignment, ProjectAssignment.id == Payment.assignment_id)
             .outerjoin(Invoice, Invoice.id == Payment.invoice_id)
             .outerjoin(AuditProject, AuditProject.id == project_key)
             .where(Payment.amount != Decimal("NaN"), *date_conditions(Payment.date, filters)))
    query = apply_scope(query, filters, assessor=Payment.assessor_id, project=project_key, location=AuditProject.location)
    if filters.status:
        query = (query.join(BALANCES, (B.id == func.coalesce(Payment.assignment_id, Payment.id)) & (B.currency == Payment.currency))
                 .where(B.status == filters.status))
    return query.order_by(Payment.date, Payment.id)


def payments(db, filters, key, workbook):
    outstanding = key == "outstanding-payments"
    summary = workbook.sheet("Summary", (("Currency", 17), ("Balances", 15), ("Total payable", 19),
                                        ("Amount paid", 19), ("Outstanding amount", 22), ("Transactions in period", 23),
                                        ("Received in period", 22)))
    balances = workbook.sheet("Balances", BALANCE_COLUMNS)
    totals = defaultdict(lambda: [0, Decimal(0), Decimal(0), Decimal(0), 0, Decimal(0)])
    for row in db.execute(balances_query(filters, outstanding)
                          .order_by(B.person_name, B.project_name, B.currency, B.id).execution_options(yield_per=1000)).mappings():
        balances.row(row["person_name"], row["assessor_login_id"], row["project_name"], row["currency"],
                     row["payable"], row["paid"], row["outstanding"], row["payable_on"], row["payment_date"], title(row["status"]))
        group = totals[row["currency"]]
        group[0] += 1
        group[1] += row["payable"]
        group[2] += row["paid"]
        group[3] += row["outstanding"]
    balances.finish()

    count = balances.count
    if not outstanding:
        transaction_sheet = workbook.sheet("Transactions", (
            ("Individual name", 28), ("Assessor ID", 19), ("Project", 28), ("Payment date", 19),
            ("Currency", 13), ("Transaction amount", 21), ("Transaction status", 20),
            ("Payment method", 19), ("Transaction reference", 27),
        ))
        for payment, person, login_id, project in db.execute(payment_transactions(filters).execution_options(yield_per=1000)):
            transaction_sheet.row(person, login_id, project, payment.date, payment.currency, payment.amount,
                                  title(payment.status), title(payment.payment_method), payment.reference)
            totals[payment.currency][4] += 1
            if payment.status.strip().lower() in {"paid", "settled", "completed"}:
                totals[payment.currency][5] += payment.amount
        transaction_sheet.finish()
        count += transaction_sheet.count
    for currency, group in sorted(totals.items()):
        summary.row(currency, *group[:4], *(group[4:] if not outstanding else [None, None]))
    summary.finish()
    return count

def projects(db, filters, _key, workbook):
    summary = workbook.sheet("Summary", (("Project status", 25), ("Projects", 15), ("Assigned people", 21),
                                         ("Completed work units", 22), ("Total budget (INR)", 22)))
    detail = workbook.sheet("Audit projects", (
        ("Project code", 19), ("Project", 30), ("Client", 25), ("Type", 22), ("Location", 22),
        ("Start date", 18), ("Deadline", 18), ("Status", 18), ("Assigned people", 18),
        ("Completed units", 19), ("Target units", 17), ("Rate (INR)", 18), ("Project amount (INR)", 22),
    ))
    project_staff = [ProjectAssignment.project_id == AuditProject.id]
    if filters.assessor:
        project_staff.append(ProjectAssignment.assessor_id == filters.assessor)
    people = select(func.count(ProjectAssignment.id)).where(*project_staff).correlate(AuditProject).scalar_subquery()
    work = (select(func.coalesce(func.sum(ProjectWork.units), 0)).join(ProjectAssignment, ProjectAssignment.id == ProjectWork.assignment_id)
            .where(*project_staff).correlate(AuditProject).scalar_subquery())
    zed = (select(func.count(Surveillance.id)).join(ProjectAssignment, ProjectAssignment.id == Surveillance.assignment_id)
           .where(*project_staff, func.lower(func.btrim(Surveillance.status)).in_(COMPLETED_STATUSES))
           .correlate(AuditProject).scalar_subquery())
    query = apply_scope(select(AuditProject, people, work + zed), filters, project=AuditProject.id, location=AuditProject.location)
    if filters.assessor:
        query = query.where(AuditProject.id.in_(participant_projects(filters.assessor)))
    if filters.status:
        query = query.where(AuditProject.status == STATUS_TO_DB.get(filters.status, filters.status))
    if filters.start or filters.end:
        query = query.where(or_(AuditProject.start_date.is_not(None), AuditProject.end_date.is_not(None)))
    if filters.start:
        query = query.where(or_(AuditProject.end_date >= filters.start, AuditProject.end_date.is_(None)))
    if filters.end:
        query = query.where(or_(AuditProject.start_date <= filters.end, AuditProject.start_date.is_(None)))
    groups = defaultdict(lambda: [0, 0, 0, Decimal(0)])
    for project, assigned, completed in db.execute(query.order_by(AuditProject.name, AuditProject.id).execution_options(yield_per=1000)):
        status = title(STATUS_FROM_DB.get(project.status, project.status))
        detail.row(project.project_code, project.name, project.client_name, project.project_type, project.location,
                   project.start_date, project.end_date, status, assigned, completed, project.target_units,
                   project.payment_rate, project.total_amount)
        group = groups[status]
        group[0] += 1
        group[1] += assigned
        group[2] += completed
        group[3] += project.total_amount or Decimal(0)
    for status, group in sorted(groups.items()):
        summary.row(status, *group)
    summary.finish(("Total", *(sum(values[i] for values in groups.values()) for i in range(4))))
    detail.finish()
    return detail.count


def invoices(db, filters, _key, workbook):
    summary = workbook.sheet("Summary", (("Currency", 17), ("Invoice status", 23), ("Invoices", 16), ("Amount", 23)))
    detail = workbook.sheet("Invoices", (
        ("Invoice number", 24), ("Client", 29), ("Project", 28), ("Billing date", 18), ("Due date", 18),
        ("Currency", 13), ("Subtotal", 17), ("Tax amount", 17), ("Total amount", 18), ("Payment status", 20),
        ("Received date", 18), ("Payment reference", 25), ("Replaces invoice", 23),
    ))
    query = (invoice_query().add_columns(AuditProject.name.label("project_name"))
             .outerjoin(AuditProject, AuditProject.id == Invoice.project_id)
             .where(*date_conditions(Invoice.issue_date, filters)))
    query = apply_scope(query, filters, project=Invoice.project_id, location=AuditProject.location)
    if filters.assessor:
        query = query.where(Invoice.project_id.in_(participant_projects(filters.assessor)))
    if filters.status:
        query = query.where(invoice_status == filters.status)
    totals = defaultdict(lambda: [0, Decimal(0)])
    for row in db.execute(query.order_by(Invoice.issue_date, Invoice.invoice_number).execution_options(yield_per=1000)):
        invoice = row.Invoice
        amount = row.subtotal + invoice.tax_amount
        status = title(row.payment_status)
        detail.row(invoice.invoice_number, invoice.bill_to, invoice.project_reference or row.project_name,
                   invoice.issue_date, invoice.due_date, invoice.currency, row.subtotal, invoice.tax_amount, amount,
                   status, invoice.paid_on, invoice.payment_reference, row.revises_number)
        group = totals[invoice.currency, status]
        group[0] += 1
        group[1] += amount
    for (currency, status), group in sorted(totals.items()):
        summary.row(currency, status, *group)
    summary.finish()
    detail.finish()
    return detail.count

