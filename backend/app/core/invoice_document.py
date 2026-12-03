from base64 import b64decode
from binascii import Error as Base64Error
from decimal import Decimal, ROUND_HALF_UP
from html import escape
from io import BytesIO
from pathlib import Path
from typing import Annotated, Literal

from PIL import Image as PillowImage
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000, pattern=r"^[^\x00]*$")]
PAGE_SIZES = {"A4": A4, "Letter": LETTER}
Sections = Literal["client", "details", "items", "terms", "payment_details"]
SECTION_DEFAULT = ["client", "details", "items", "terms", "payment_details"]


class InvoiceTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Annotated[str, StringConstraints(min_length=1, max_length=40)] = "base-1"
    heading: Text = "Invoice"
    accent: Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")] = "#244e40"
    paper: Literal["A4", "Letter"] = "A4"
    margin: int = Field(default=45, ge=30, le=70)
    business_address: Text | None = None
    business_tax_id: Text | None = None
    business_contact: Text | None = None
    payment_details: Text | None = None
    footer: Text | None = None
    logo_base64: str | None = Field(default=None, max_length=1_400_000, repr=False)
    sections: list[Sections] = Field(default_factory=lambda: SECTION_DEFAULT.copy())

    @field_validator("sections")
    @classmethod
    def required_sections(cls, value):
        if sorted(value) != sorted(SECTION_DEFAULT):
            raise ValueError("List each invoice section exactly once.")
        return value

    @field_validator("logo_base64")
    @classmethod
    def safe_logo(cls, value):
        if value:
            try:
                data = b64decode(value, validate=True)
                with PillowImage.open(BytesIO(data), formats=["PNG", "JPEG"]) as image:
                    if image.width * image.height > 2_000_000 or getattr(image, "is_animated", False):
                        raise ValueError("The invoice logo must be a still image under two megapixels.")
                    image.verify()
            except (Base64Error, OSError, PillowImage.DecompressionBombError) as error:
                raise ValueError("Use an embedded PNG or JPEG logo.") from error
        return value


def load_template(path: str | None) -> InvoiceTemplate:
    if not path:
        return InvoiceTemplate()
    with Path(path).open("rb") as source:
        raw = source.read(1_600_001)
    if len(raw) > 1_600_000:
        raise ValueError("Invoice template exceeds its size limit.")
    return InvoiceTemplate.model_validate_json(raw)


def choose_fonts() -> tuple[str, str]:
    locations = (
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    )
    for normal, bold in locations:
        if Path(normal).is_file() and Path(bold).is_file():
            pdfmetrics.registerFont(TTFont("InvoiceRegular", normal))
            pdfmetrics.registerFont(TTFont("InvoiceBold", bold))
            return "InvoiceRegular", "InvoiceBold"
    return "Helvetica", "Helvetica-Bold"


REGULAR, BOLD = choose_fonts()


def line_total(quantity, unit_price):
    return (Decimal(quantity) * Decimal(unit_price)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def render_invoice(template: InvoiceTemplate, invoice: dict, items: list[dict], *, preview=False) -> bytes:
    """Render from invoice data and a template version, independently of billing routes."""
    output = BytesIO()
    document = SimpleDocTemplate(output, pagesize=PAGE_SIZES[template.paper],
                                 rightMargin=template.margin, leftMargin=template.margin,
                                 topMargin=template.margin, bottomMargin=template.margin,
                                 title=invoice.get("invoice_number") or template.heading, author="P & P Associates")
    accent = colors.HexColor(template.accent)
    rule = colors.HexColor("#d6dfd8")
    regular = ParagraphStyle("invoice", fontName=REGULAR, fontSize=10, leading=15, textColor=colors.HexColor("#22362c"))
    meta = ParagraphStyle("meta", parent=regular, fontSize=9, leading=13)
    heading = ParagraphStyle("heading", parent=regular, fontName=BOLD, fontSize=23, leading=29, textColor=accent)
    strong = ParagraphStyle("strong", parent=regular, fontName=BOLD)
    right = ParagraphStyle("right", parent=regular, alignment=TA_RIGHT)
    right_strong = ParagraphStyle("right strong", parent=strong, alignment=TA_RIGHT)
    small_right = ParagraphStyle("meta right", parent=meta, alignment=TA_RIGHT)

    def p(value, style=regular):
        return Paragraph(escape(str(value if value is not None else "")).replace("\n", "<br/>"), style)

    def money(value):
        return f"{invoice['currency']} {value:,.2f}"

    issuer = [p("P & P Associates", strong)]
    if template.logo_base64:
        logo = Image(BytesIO(b64decode(template.logo_base64, validate=True)))
        scale = min(1, 126 / logo.imageWidth, 52 / logo.imageHeight)
        logo.drawWidth, logo.drawHeight = logo.imageWidth * scale, logo.imageHeight * scale
        issuer.insert(0, logo)
    issuer.extend(p(value, meta) for value in (
        template.business_address, f"Tax ID {template.business_tax_id}" if template.business_tax_id else None,
        template.business_contact,
    ) if value)
    identifiers = [p(template.heading, ParagraphStyle("heading right", parent=heading, alignment=TA_RIGHT)),
                   p("Preview" if preview else invoice["invoice_number"], right_strong)]
    intro = Table([[issuer, identifiers]], colWidths=[document.width * .56, document.width * .44])
    intro.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("LEFTPADDING", (0, 0), (0, 0), 0), ("RIGHTPADDING", (1, 0), (1, 0), 0),
                              ("LINEBELOW", (0, 0), (-1, -1), .7, rule),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 13)]))

    people = [p("Bill to", strong), p(invoice["bill_to"] or "Client name")]
    people.extend(p(value, meta) for value in (invoice.get("client_address"),
                  f"Client tax ID {invoice['client_tax_id']}" if invoice.get("client_tax_id") else None) if value)
    details = [p(f"Billing date   {invoice.get('issue_date') or '—'}", meta)]
    for field, label in (("due_date", "Due date"), ("project_reference", "Project"),
                         ("revises_number", "Replaces invoice")):
        if invoice.get(field):
            details.append(p(f"{label}   {invoice[field]}", meta))

    rows = [[p("Service", strong), p("Qty", right_strong), p("Unit price", right_strong), p("Amount", right_strong)]]
    subtotal = Decimal("0")
    for line in items:
        amount = line_total(line["quantity"], line["unit_price"])
        subtotal += amount
        rows.append([p(line["description"]), p(f"{Decimal(line['quantity']).normalize():f}", right),
                     p(money(Decimal(line["unit_price"])), right), p(money(amount), right)])
    tax = Decimal(invoice.get("tax_amount") or 0)
    lines = LongTable(rows, colWidths=[document.width * f for f in (.46, .11, .21, .22)], repeatRows=1)
    lines.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f0f4f0")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7), ("LINEBELOW", (0, 0), (-1, -1), .35, rule),
    ]))
    totals = []
    if tax or invoice.get("tax_label"):
        totals.extend([p(f"Subtotal   {money(subtotal)}", right), p(f"{invoice.get('tax_label') or 'Tax'}   {money(tax)}", right)])
    totals.append(p(f"Total   {money(subtotal + tax)}", right_strong))
    blocks = {
        "client": people, "details": details, "items": [lines, Spacer(1, 10), *totals],
        "terms": [p("Payment terms", strong), p(invoice["payment_terms"])] if invoice.get("payment_terms") else [],
        "payment_details": [p("Payment details", strong), p(template.payment_details)] if template.payment_details else [],
    }
    story = [intro, Spacer(1, 14)]
    for section in template.sections:
        if blocks[section]:
            story.extend([*blocks[section], Spacer(1, 13)])
    if template.footer:
        story.append(p(template.footer, meta))

    def footer(canvas, doc):
        canvas.setFont(REGULAR, 8)
        canvas.setFillColor(colors.HexColor("#5b6b61"))
        canvas.drawRightString(doc.pagesize[0] - template.margin, template.margin - 12, str(doc.page))

    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
