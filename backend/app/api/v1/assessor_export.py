from datetime import datetime, timedelta, timezone
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import select

from app.api.v1.screenshot_links import screenshot_links
from app.db.assessor_reports import directory_totals, report_payments, report_projects, report_records, surveillance_counts
from app.db.models import AuditProject, ProjectAssignment, Screenshot, Surveillance

INDIA_TZ = timezone(timedelta(hours=5, minutes=30))


def add_sheet(workbook, title, columns):
    sheet = workbook.create_sheet(title)
    sheet.freeze_panes = "A2"
    headings = []
    for label in columns:
        cell = WriteOnlyCell(sheet, value=label)
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = PatternFill("solid", fgColor="245C46")
        sheet.column_dimensions[get_column_letter(len(headings) + 1)].width = 24
        headings.append(cell)
    sheet.append(headings)
    return sheet


def add_row(sheet, *values):
    cells = []
    for value in values:
        if isinstance(value, datetime) and value.tzinfo is not None:
            value = value.astimezone(INDIA_TZ).replace(tzinfo=None)
        cell = WriteOnlyCell(sheet, value=value)
        if isinstance(value, str):
            # Keep uploaded/user-entered cell values as literal Excel text.
            cell.data_type = "s"
        cells.append(cell)
    sheet.append(cells)


def workbook_bytes(db, account, filters):
    workbook = Workbook(write_only=True)
    records = report_records(account.id, filters)
    totals = surveillance_counts(db, records)
    summary = add_sheet(workbook, "Assessor", ("Field", "Value"))
    for label, value in [
        ("Full name", account.full_name), ("Assessor ID", account.login_id), ("Email", account.email),
        ("Phone", account.phone), ("Account status", "Pending approval" if account.registration_pending else "Active" if account.active else "Inactive"),
        ("From date", filters.start), ("To date", filters.end), ("Location filter", filters.location or "All"),
        ("Completion filter", filters.completion or "All"), ("Project filter", str(filters.project) if filters.project else "All"),
        ("Total ZED IDs", totals["total_zed_ids"]), ("Completed ZED IDs", totals["completed_zed_ids"]),
        ("Full completed", totals["full_completed"]), ("NC", totals["nc_count"]),
    ]:
        add_row(summary, label, value)

    balance = add_sheet(workbook, "Outstanding balance", ("Currency", "All-time outstanding"))
    for item in directory_totals(db, [account])[account.id]["outstanding"]:
        add_row(balance, item["currency"], item["amount"])

    surveillance = add_sheet(workbook, "Surveillance", ("Date", "ZED ID", "Company", "Location", "Completion", "Outcome", "Project"))
    query = records.add_columns(AuditProject.name).outerjoin(ProjectAssignment, ProjectAssignment.id == Surveillance.assignment_id)
    query = query.outerjoin(AuditProject, AuditProject.id == ProjectAssignment.project_id)
    for record, project_name in db.execute(query.order_by(Surveillance.date.desc(), Surveillance.id).execution_options(yield_per=1000)):
        add_row(surveillance, record.date, record.zed_id, record.company, record.location, record.status,
                record.outcome.upper() if record.outcome else None, project_name)

    screenshots = add_sheet(workbook, "Screenshots", ("Screenshot ID", "ZED ID", "Surveillance date", "Uploaded (IST)", "Content type"))
    filtered = records.subquery()
    screenshot_query = select(Screenshot.id, filtered.c.zed_id, filtered.c.surveillance_date, Screenshot.uploaded_at, Screenshot.content_type)
    links = screenshot_links()
    screenshot_query = screenshot_query.join(links, links.c.screenshot_id == Screenshot.id).join(filtered, filtered.c.id == links.c.record_id)
    for row in db.execute(screenshot_query.order_by(Screenshot.uploaded_at.desc().nulls_last(), Screenshot.id).execution_options(yield_per=1000)):
        add_row(screenshots, str(row.id), row.zed_id, row.surveillance_date, row.uploaded_at, row.content_type)

    projects = add_sheet(workbook, "Audit projects", ("Project code", "Project name", "Client", "Assignment status", "Assigned (IST)"))
    project_query = report_projects(account.id)
    if filters.project:
        project_query = project_query.where(AuditProject.id == filters.project)
    for row in db.execute(project_query):
        add_row(projects, row.project_code, row.name, row.client_name, row.status, row.assigned_at)

    payments = add_sheet(workbook, "Payments", ("Date", "Reference", "Currency", "Amount", "Status"))
    for payment in db.scalars(report_payments(account.id, filters).execution_options(yield_per=1000)):
        add_row(payments, payment.date, payment.reference, payment.currency, payment.amount, payment.status)

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
