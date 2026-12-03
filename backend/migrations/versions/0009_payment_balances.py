"""Establish assignment payable amounts while retaining historical payment rows."""
from alembic import op

revision = "0009_payment_balances"
down_revision = "0008_audit_project_management"
branch_labels = None
depends_on = None

DDL = """
CREATE TABLE assignment_payables (
    assignment_id uuid NOT NULL REFERENCES project_assignments(id) ON DELETE RESTRICT,
    currency varchar(3) NOT NULL,
    total_amount numeric NOT NULL,
    payable_on date NOT NULL,
    PRIMARY KEY (assignment_id, currency),
    CONSTRAINT ck_payable_amount CHECK (
        total_amount >= 0 AND total_amount < 'Infinity'::numeric AND scale(total_amount) <= 2
    ),
    CONSTRAINT ck_payable_currency CHECK (currency ~ '^[A-Z]{3}$')
);
ALTER TABLE payments ADD COLUMN payment_method varchar(20),
    ADD CONSTRAINT ck_payment_method CHECK (payment_method IN ('bank_transfer','upi','cash','cheque','other'));
INSERT INTO assignment_payables (assignment_id, currency, total_amount, payable_on)
SELECT assignment_id, currency, sum(amount), min(date)
FROM payments
WHERE assignment_id IS NOT NULL AND amount <> 'NaN'::numeric
  AND lower(btrim(status)) IN ('paid','settled','completed','unpaid','outstanding','pending','due','overdue')
GROUP BY assignment_id, currency;
CREATE VIEW payment_balances AS
WITH active_payments AS (
    SELECT p.*, lower(btrim(p.status)) IN ('paid','settled','completed') AS received
    FROM payments p
    WHERE p.amount <> 'NaN'::numeric
      AND lower(btrim(p.status)) IN ('paid','settled','completed','unpaid','outstanding','pending','due','overdue')
), paid_totals AS (
    SELECT assignment_id, currency, coalesce(sum(amount) FILTER (WHERE received),0) AS paid
    FROM active_payments WHERE assignment_id IS NOT NULL GROUP BY assignment_id, currency
), last_paid AS (
    SELECT DISTINCT ON (assignment_id,currency) assignment_id,currency,date,reference,payment_method
    FROM active_payments WHERE assignment_id IS NOT NULL AND received
    ORDER BY assignment_id,currency,date DESC,id DESC
), assignment_rows AS (
    SELECT a.id AS id, a.id AS assignment_id, a.assessor_id, a.worker_id,
           coalesce(a.assessor_id,a.worker_id) AS person_id,
           coalesce(u.full_name,w.full_name) AS person_name, u.login_id AS assessor_login_id,
           a.project_id, j.name AS project_name, coalesce(b.currency,'INR') AS currency,
           b.total_amount AS payable, coalesce(t.paid,0) AS paid, b.payable_on,
           l.date AS payment_date, l.payment_method, l.reference
    FROM project_assignments a JOIN audit_projects j ON j.id=a.project_id
    LEFT JOIN users u ON u.id=a.assessor_id LEFT JOIN project_workers w ON w.id=a.worker_id
    LEFT JOIN assignment_payables b ON b.assignment_id=a.id
    LEFT JOIN paid_totals t ON t.assignment_id=a.id AND t.currency=b.currency
    LEFT JOIN last_paid l ON l.assignment_id=a.id AND l.currency=b.currency
), all_rows AS (
    SELECT * FROM assignment_rows
    UNION ALL
    SELECT p.id, NULL::uuid, p.assessor_id, p.worker_id, p.assessor_id, u.full_name, u.login_id,
           i.project_id, j.name, p.currency, p.amount, CASE WHEN p.received THEN p.amount ELSE 0 END,
           p.date, CASE WHEN p.received THEN p.date END, p.payment_method, p.reference
    FROM active_payments p JOIN users u ON u.id=p.assessor_id
    LEFT JOIN invoices i ON i.id=p.invoice_id LEFT JOIN audit_projects j ON j.id=i.project_id
    WHERE p.assignment_id IS NULL
)
SELECT *, payable-paid AS outstanding,
       CASE WHEN payable IS NULL THEN NULL WHEN paid >= payable THEN 'paid'
            WHEN paid > 0 THEN 'partially_paid' ELSE 'unpaid' END AS status
FROM all_rows;
"""


def upgrade():
    for statement in DDL.strip().rstrip(";").split(";\n"):
        op.execute(statement)


def downgrade():
    raise RuntimeError("Downgrading would discard payment balances or methods. Restore a backup instead.")
