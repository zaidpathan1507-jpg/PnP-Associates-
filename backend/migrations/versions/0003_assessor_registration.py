"""Track assessor registrations awaiting administrative review."""
from alembic import op

revision = "0003_assessor_registration"
down_revision = "0002_business_schema"
branch_labels = None
depends_on = None

DDL = """
ALTER TABLE users ADD COLUMN registration_pending boolean DEFAULT false NOT NULL;
ALTER TABLE users ADD CONSTRAINT ck_users_pending_assessor CHECK (NOT registration_pending OR (role = 'assessor' AND NOT active));
CREATE UNIQUE INDEX uq_users_pending_email ON users (lower(email)) WHERE registration_pending;
"""


def upgrade():
    for statement in DDL.strip().rstrip(";").split(";\n"):
        op.execute(statement)


def downgrade():
    raise RuntimeError("Downgrading would discard assessor approval status. Restore a backup instead.")
