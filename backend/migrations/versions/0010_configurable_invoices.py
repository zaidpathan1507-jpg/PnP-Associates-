"""Add generated invoice documents, numbering and immutable correction links."""
from alembic import op

revision = "0010_configurable_invoices"
down_revision = "0009_payment_balances"
branch_labels = None
depends_on = None

DDL = """
CREATE SEQUENCE pp_invoice_number_seq AS bigint;
SELECT setval('pp_invoice_number_seq', COALESCE(MAX(substring(invoice_number FROM 5)::bigint), 0) + 1, false)
FROM invoices WHERE invoice_number ~ '^PPA-[0-9]{1,15}$';
ALTER TABLE invoices
    ADD COLUMN client_address text,
    ADD COLUMN client_tax_id varchar(100),
    ADD COLUMN project_reference varchar(250),
    ADD COLUMN tax_label varchar(100),
    ADD COLUMN tax_amount numeric(14,2) NOT NULL DEFAULT 0,
    ADD COLUMN payment_terms text,
    ADD COLUMN template_snapshot jsonb,
    ADD COLUMN document_pdf bytea,
    ADD COLUMN request_id uuid UNIQUE,
    ADD COLUMN request_digest varchar(64),
    ADD COLUMN revises_invoice_id uuid UNIQUE REFERENCES invoices(id) ON DELETE RESTRICT,
    ADD COLUMN correction_reason varchar(500),
    ADD COLUMN paid_on date,
    ADD COLUMN payment_reference varchar(120),
    ADD CONSTRAINT ck_invoice_tax CHECK (tax_amount >= 0 AND tax_amount <> 'NaN'::numeric AND (tax_amount = 0 OR tax_label IS NOT NULL)),
    ADD CONSTRAINT ck_invoice_request CHECK ((request_id IS NULL) = (request_digest IS NULL)),
    ADD CONSTRAINT ck_invoice_revision CHECK ((revises_invoice_id IS NULL) = (correction_reason IS NULL)),
    ADD CONSTRAINT ck_invoice_document CHECK ((template_snapshot IS NULL) = (document_pdf IS NULL));
"""


def upgrade():
    for statement in DDL.strip().rstrip(";").split(";\n"):
        op.execute(statement)


def downgrade():
    raise RuntimeError("Downgrading would discard issued invoice documents and correction history.")
