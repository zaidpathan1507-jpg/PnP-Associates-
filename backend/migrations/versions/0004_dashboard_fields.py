"""Store reporting dates and explicit surveillance outcomes."""
from alembic import op
import sqlalchemy as sa

revision = "0004_dashboard_fields"
down_revision = "0003_assessor_registration"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("created_at", sa.DateTime(timezone=True), nullable=True))
    op.alter_column("users", "created_at", server_default=sa.func.now())
    op.create_index("ix_users_created_at", "users", ["created_at"])
    op.add_column("surveillance_records", sa.Column("outcome", sa.String(4), nullable=True))
    op.create_check_constraint("ck_surveillance_outcome", "surveillance_records", "outcome IN ('full', 'nc')")
    op.execute("""
        UPDATE surveillance_records
        SET outcome = CASE
          WHEN lower(btrim(completion_status)) IN ('full', 'full completed', 'full_completed') THEN 'full'
          WHEN lower(btrim(completion_status)) IN ('nc', 'non-conformity', 'non_conformity') THEN 'nc'
        END
        WHERE lower(btrim(completion_status)) IN
          ('full', 'full completed', 'full_completed', 'nc', 'non-conformity', 'non_conformity')
    """)
    op.create_index("ix_screenshots_uploaded_at", "uploaded_screenshots", [sa.text("uploaded_at DESC"), "id"])


def downgrade():
    raise RuntimeError("Downgrading discards reporting dates and surveillance outcomes. Restore a backup instead.")
