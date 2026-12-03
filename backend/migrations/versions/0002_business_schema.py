"""Add the related business schema while preserving existing account and record IDs."""
from alembic import op

revision = "0002_business_schema"
down_revision = "0001_auth_baseline"
branch_labels = None
depends_on = None

DDL = """
ALTER TABLE accounts RENAME TO users;
ALTER TABLE users RENAME CONSTRAINT accounts_role_check TO users_role_check;
ALTER TABLE users ADD CONSTRAINT uq_users_id_role UNIQUE (id, role);
ALTER INDEX ix_accounts_role RENAME TO ix_users_role;

CREATE TABLE assessors (
    user_id uuid PRIMARY KEY,
    user_role varchar(16) DEFAULT 'assessor' NOT NULL,
    CONSTRAINT ck_assessors_role CHECK (user_role = 'assessor'),
    CONSTRAINT fk_assessors_user_role FOREIGN KEY (user_id, user_role) REFERENCES users (id, role) ON DELETE RESTRICT ON UPDATE RESTRICT
);
INSERT INTO assessors (user_id) SELECT id FROM users WHERE role = 'assessor';

CREATE TABLE audit_projects (
    id uuid PRIMARY KEY, project_code varchar(64) UNIQUE NOT NULL, name varchar(200) NOT NULL,
    client_name varchar(200) NOT NULL, location varchar(300), start_date date, end_date date,
    status varchar(16) DEFAULT 'planned' NOT NULL,
    CONSTRAINT ck_projects_status CHECK (status IN ('planned', 'active', 'completed', 'cancelled')),
    CONSTRAINT ck_projects_dates CHECK (end_date >= start_date)
);
CREATE INDEX ix_audit_projects_status ON audit_projects (status);
CREATE TABLE project_assignments (
    id uuid PRIMARY KEY, project_id uuid NOT NULL REFERENCES audit_projects (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    assessor_id uuid NOT NULL REFERENCES assessors (user_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    assigned_at timestamptz DEFAULT now() NOT NULL, status varchar(16) DEFAULT 'assigned' NOT NULL,
    CONSTRAINT uq_assignment_project_assessor UNIQUE (project_id, assessor_id),
    CONSTRAINT uq_assignment_id_assessor UNIQUE (id, assessor_id),
    CONSTRAINT ck_assignments_status CHECK (status IN ('assigned', 'in_progress', 'completed', 'cancelled'))
);
CREATE INDEX ix_project_assignments_assessor_id ON project_assignments (assessor_id);

ALTER TABLE surveillance_records DROP CONSTRAINT surveillance_records_assessor_id_fkey;
ALTER TABLE surveillance_records ADD FOREIGN KEY (assessor_id) REFERENCES assessors (user_id) ON DELETE RESTRICT ON UPDATE RESTRICT;
ALTER TABLE surveillance_records RENAME COLUMN date TO surveillance_date;
ALTER TABLE surveillance_records RENAME COLUMN status TO completion_status;
ALTER TABLE surveillance_records ADD COLUMN location varchar(300), ADD COLUMN uploaded_at timestamptz,
    ADD COLUMN original_screenshot_id uuid, ADD COLUMN ocr_confidence numeric(5, 4),
    ADD COLUMN verification_status varchar(16) DEFAULT 'pending' NOT NULL;
ALTER TABLE surveillance_records ALTER COLUMN uploaded_at SET DEFAULT now(), ALTER COLUMN completion_status SET DEFAULT 'pending';
ALTER TABLE surveillance_records ADD CONSTRAINT ck_surveillance_zed_id CHECK (length(btrim(zed_id)) > 0),
    ADD CONSTRAINT ck_surveillance_completion CHECK (length(btrim(completion_status)) > 0),
    ADD CONSTRAINT ck_surveillance_confidence CHECK (ocr_confidence BETWEEN 0 AND 1),
    ADD CONSTRAINT ck_surveillance_verification CHECK (verification_status IN ('pending', 'verified', 'rejected'));
CREATE UNIQUE INDEX uq_surveillance_zed_id_normalized ON surveillance_records (upper(btrim(zed_id)));
DROP INDEX ix_surveillance_records_assessor_id;
CREATE INDEX ix_surveillance_owner_date ON surveillance_records (assessor_id, surveillance_date DESC, id);
CREATE INDEX ix_surveillance_date ON surveillance_records (surveillance_date DESC, id);
CREATE INDEX ix_surveillance_records_verification_status ON surveillance_records (verification_status);

ALTER TABLE surveillance_screenshots RENAME TO uploaded_screenshots;
ALTER TABLE uploaded_screenshots RENAME CONSTRAINT surveillance_screenshots_content_type_check TO ck_screenshots_content_type;
ALTER TABLE uploaded_screenshots DROP CONSTRAINT surveillance_screenshots_surveillance_id_fkey;
ALTER TABLE uploaded_screenshots ADD FOREIGN KEY (surveillance_id) REFERENCES surveillance_records (id) ON DELETE RESTRICT ON UPDATE RESTRICT;
ALTER TABLE uploaded_screenshots ADD COLUMN uploaded_by uuid REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    ADD COLUMN uploaded_at timestamptz, ADD COLUMN sha256_hash varchar(64) GENERATED ALWAYS AS (encode(sha256(content), 'hex')) STORED NOT NULL,
    ADD CONSTRAINT ck_screenshots_content CHECK (octet_length(content) > 0),
    ADD CONSTRAINT uq_screenshots_record_id UNIQUE (surveillance_id, id),
    ADD CONSTRAINT uploaded_screenshots_sha256_hash_key UNIQUE (sha256_hash);
ALTER TABLE uploaded_screenshots ALTER COLUMN uploaded_at SET DEFAULT now();
CREATE INDEX ix_uploaded_screenshots_uploaded_by ON uploaded_screenshots (uploaded_by);
DROP INDEX ix_surveillance_screenshots_surveillance_id;
UPDATE surveillance_records AS record SET original_screenshot_id = image.id
    FROM uploaded_screenshots AS image
    WHERE image.surveillance_id = record.id
      AND NOT EXISTS (SELECT 1 FROM uploaded_screenshots other WHERE other.surveillance_id = record.id AND other.id <> image.id);
ALTER TABLE surveillance_records ADD CONSTRAINT fk_surveillance_original_screenshot
    FOREIGN KEY (id, original_screenshot_id) REFERENCES uploaded_screenshots (surveillance_id, id) ON DELETE RESTRICT ON UPDATE RESTRICT;

CREATE TABLE invoices (
    id uuid PRIMARY KEY, invoice_number varchar(64) UNIQUE NOT NULL,
    project_id uuid REFERENCES audit_projects (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    bill_to varchar(200) NOT NULL, currency varchar(3) DEFAULT 'INR' NOT NULL,
    issue_date date NOT NULL, due_date date, status varchar(16) DEFAULT 'draft' NOT NULL,
    CONSTRAINT uq_invoices_id_currency UNIQUE (id, currency),
    CONSTRAINT ck_invoices_currency CHECK (currency ~ '^[A-Z]{3}$'),
    CONSTRAINT ck_invoices_status CHECK (status IN ('draft', 'issued', 'paid', 'void')),
    CONSTRAINT ck_invoices_dates CHECK (due_date >= issue_date)
);
CREATE INDEX ix_invoices_project_id ON invoices (project_id);
CREATE INDEX ix_invoices_issue_date ON invoices (issue_date DESC, id);
CREATE TABLE invoice_items (
    id uuid PRIMARY KEY, invoice_id uuid NOT NULL REFERENCES invoices (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    surveillance_id uuid REFERENCES surveillance_records (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    line_number integer NOT NULL, description varchar(300) NOT NULL,
    quantity numeric(12, 3) NOT NULL, unit_price numeric(14, 2) NOT NULL,
    line_total numeric(24, 2) GENERATED ALWAYS AS (round(quantity * unit_price, 2)) STORED NOT NULL,
    CONSTRAINT uq_invoice_items_line UNIQUE (invoice_id, line_number),
    CONSTRAINT ck_invoice_items_amounts CHECK (line_number > 0 AND quantity > 0 AND unit_price >= 0)
);
CREATE INDEX ix_invoice_items_surveillance_id ON invoice_items (surveillance_id);

ALTER TABLE assessor_payments RENAME TO payments;
ALTER TABLE payments DROP CONSTRAINT assessor_payments_assessor_id_fkey;
ALTER TABLE payments ADD FOREIGN KEY (assessor_id) REFERENCES assessors (user_id) ON DELETE RESTRICT ON UPDATE RESTRICT;
ALTER TABLE payments ADD COLUMN assignment_id uuid, ADD COLUMN invoice_id uuid,
    ADD CONSTRAINT ck_payments_amount CHECK (amount >= 0),
    ADD CONSTRAINT ck_payments_currency CHECK (currency ~ '^[A-Z]{3}$'),
    ADD CONSTRAINT fk_payments_assignment_owner FOREIGN KEY (assignment_id, assessor_id) REFERENCES project_assignments (id, assessor_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    ADD CONSTRAINT fk_payments_invoice_currency FOREIGN KEY (invoice_id, currency) REFERENCES invoices (id, currency) ON DELETE RESTRICT ON UPDATE RESTRICT;
ALTER TABLE payments ALTER COLUMN currency SET DEFAULT 'INR';
DROP INDEX ix_assessor_payments_assessor_id;
CREATE INDEX ix_payments_owner_date ON payments (assessor_id, date DESC, id);
CREATE INDEX ix_payments_date ON payments (date DESC, id);
CREATE INDEX ix_payments_assignment_id ON payments (assignment_id);
CREATE INDEX ix_payments_invoice_id ON payments (invoice_id);

CREATE TABLE activity_logs (
    id uuid PRIMARY KEY, actor_user_id uuid REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    action varchar(64) NOT NULL, entity_type varchar(64) NOT NULL, entity_id uuid NOT NULL,
    occurred_at timestamptz DEFAULT now() NOT NULL, details jsonb DEFAULT '{}'::jsonb NOT NULL, description text
);
CREATE INDEX ix_activity_logs_actor_user_id ON activity_logs (actor_user_id);
CREATE INDEX ix_activity_target ON activity_logs (entity_type, entity_id);
CREATE INDEX ix_activity_time ON activity_logs (occurred_at DESC, id);
"""


def upgrade():
    for statement in DDL.strip().rstrip(";").split(";\n"):
        op.execute(statement)


def downgrade():
    raise RuntimeError("Downgrading would discard business records or their links. Restore a backup instead.")
