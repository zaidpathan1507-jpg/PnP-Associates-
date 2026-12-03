"""Add flexible project metadata, worker assignments and external audit work."""
from alembic import op

revision = "0008_audit_project_management"
down_revision = "0007_zed_duplicate_keys"
branch_labels = None
depends_on = None

DDL = """
ALTER TABLE audit_projects
    ADD COLUMN project_type varchar(120) NOT NULL DEFAULT 'General audit',
    ADD COLUMN description text,
    ADD COLUMN payment_rate numeric(14,2),
    ADD COLUMN total_amount numeric(14,2),
    ADD COLUMN target_units integer,
    ADD CONSTRAINT ck_project_amounts CHECK (
        (payment_rate >= 0 AND payment_rate <> 'NaN'::numeric) AND
        (total_amount >= 0 AND total_amount <> 'NaN'::numeric)
    ),
    ADD CONSTRAINT ck_project_target CHECK (target_units > 0),
    DROP CONSTRAINT ck_projects_status,
    ADD CONSTRAINT ck_projects_status CHECK (status IN ('planned', 'active', 'completed', 'on_hold', 'cancelled'));
CREATE TABLE project_workers (
    id uuid PRIMARY KEY,
    full_name varchar(120) NOT NULL,
    CONSTRAINT ck_project_worker_name CHECK (length(btrim(full_name)) > 0)
);
ALTER TABLE project_assignments
    ALTER COLUMN assessor_id DROP NOT NULL,
    ADD COLUMN worker_id uuid REFERENCES project_workers(id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    ADD CONSTRAINT ck_project_assignment_person CHECK (num_nonnulls(assessor_id, worker_id) = 1),
    ADD CONSTRAINT uq_assignment_project_worker UNIQUE(project_id, worker_id),
    ADD CONSTRAINT uq_assignment_id_worker UNIQUE(id, worker_id);
CREATE INDEX ix_project_assignments_worker_id ON project_assignments(worker_id);
ALTER TABLE payments
    ALTER COLUMN assessor_id DROP NOT NULL,
    ADD COLUMN worker_id uuid REFERENCES project_workers(id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    ADD CONSTRAINT ck_payment_person CHECK (num_nonnulls(assessor_id, worker_id) = 1 AND (worker_id IS NULL OR assignment_id IS NOT NULL)),
    ADD CONSTRAINT fk_payment_assignment_worker FOREIGN KEY (assignment_id, worker_id)
        REFERENCES project_assignments(id, worker_id) ON DELETE RESTRICT ON UPDATE RESTRICT;
CREATE INDEX ix_payments_worker_id ON payments(worker_id);
CREATE TABLE project_work (
    id uuid PRIMARY KEY,
    assignment_id uuid NOT NULL REFERENCES project_assignments(id) ON DELETE RESTRICT ON UPDATE RESTRICT,
    title varchar(200) NOT NULL,
    completed_on date NOT NULL,
    units int NOT NULL,
    evidence bytea,
    content_type varchar(32),
    CONSTRAINT ck_work_units CHECK (units > 0),
    CONSTRAINT ck_work_evidence CHECK ((evidence IS NULL AND content_type IS NULL)
        OR (evidence IS NOT NULL AND content_type IS NOT NULL AND content_type IN ('image/png', 'image/jpeg', 'image/webp')
            AND octet_length(evidence) BETWEEN 1 AND 5242880))
);
CREATE INDEX ix_project_work_assignment_id ON project_work(assignment_id);
"""


def upgrade():
    for statement in DDL.strip().rstrip(";").split(";\n"):
        op.execute(statement)


def downgrade():
    raise RuntimeError("Downgrading would discard project records or worker payments. Restore a backup instead.")
