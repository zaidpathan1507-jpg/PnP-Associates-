"""Create the original schema or adopt the earlier unversioned installation."""
from alembic import context, op
from sqlalchemy import inspect

revision = "0001_auth_baseline"
down_revision = None
branch_labels = None
depends_on = None

COLUMNS = {
    "accounts": {"id", "login_id", "full_name", "email", "phone", "password_hash", "role", "active"},
    "auth_sessions": {"id", "account_id", "expires_at"},
    "login_limits": {"key", "window", "attempts"},
    "surveillance_records": {"id", "assessor_id", "zed_id", "company", "date", "status"},
    "surveillance_screenshots": {"id", "surveillance_id", "content_type", "content"},
    "assessor_payments": {"id", "assessor_id", "reference", "amount", "currency", "date", "status"},
}

DDL = """
CREATE TABLE accounts (
    id uuid PRIMARY KEY, login_id varchar(64) UNIQUE NOT NULL, full_name varchar(120) NOT NULL,
    email varchar(254) NOT NULL, phone varchar(24), password_hash varchar(255) NOT NULL,
    role varchar(16) NOT NULL CHECK (role IN ('administrator', 'assessor')), active boolean NOT NULL
);
CREATE INDEX ix_accounts_role ON accounts (role);
CREATE TABLE auth_sessions (
    id uuid PRIMARY KEY, account_id uuid NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);
CREATE INDEX ix_auth_sessions_account_id ON auth_sessions (account_id);
CREATE INDEX ix_auth_sessions_expires_at ON auth_sessions (expires_at);
CREATE TABLE login_limits (key varchar(64) PRIMARY KEY, "window" integer NOT NULL, attempts integer NOT NULL);
CREATE TABLE surveillance_records (
    id uuid PRIMARY KEY, assessor_id uuid NOT NULL REFERENCES accounts (id), zed_id varchar(120) NOT NULL,
    company varchar(200) NOT NULL, date date NOT NULL, status varchar(40) NOT NULL
);
CREATE INDEX ix_surveillance_records_assessor_id ON surveillance_records (assessor_id);
CREATE TABLE surveillance_screenshots (
    id uuid PRIMARY KEY, surveillance_id uuid NOT NULL REFERENCES surveillance_records (id) ON DELETE CASCADE,
    content_type varchar(32) NOT NULL CHECK (content_type IN ('image/png', 'image/jpeg', 'image/webp')),
    content bytea NOT NULL
);
CREATE INDEX ix_surveillance_screenshots_surveillance_id ON surveillance_screenshots (surveillance_id);
CREATE TABLE assessor_payments (
    id uuid PRIMARY KEY, assessor_id uuid NOT NULL REFERENCES accounts (id), reference varchar(120) NOT NULL,
    amount numeric(14, 2) NOT NULL, currency varchar(3) NOT NULL, date date NOT NULL, status varchar(40) NOT NULL
);
CREATE INDEX ix_assessor_payments_assessor_id ON assessor_payments (assessor_id);
"""


def upgrade():
    if not context.is_offline_mode():
        schema = inspect(op.get_bind())
        tables = set(schema.get_table_names()) - {"alembic_version"}
        if tables:
            if tables != COLUMNS.keys() or any(
                {column["name"] for column in schema.get_columns(name)} != columns
                for name, columns in COLUMNS.items()
            ):
                raise RuntimeError("Unexpected schema. Use an empty database or the original P & P Associates schema.")
            return
    for statement in DDL.strip().rstrip(";").split(";\n"):
        op.execute(statement)


def downgrade():
    raise RuntimeError("Baseline removal would delete application data. Restore a backup instead.")
