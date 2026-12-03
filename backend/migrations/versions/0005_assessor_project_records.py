"""Link surveillance records to the assessor's audit assignment."""
from alembic import op
import sqlalchemy as sa

revision = "0005_assessor_project_records"
down_revision = "0004_dashboard_fields"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("surveillance_records", sa.Column("assignment_id", sa.Uuid(), nullable=True))
    op.create_foreign_key("fk_surveillance_assignment_assessor", "surveillance_records", "project_assignments",
                          ["assignment_id", "assessor_id"], ["id", "assessor_id"],
                          ondelete="RESTRICT", onupdate="RESTRICT")
    op.create_index("ix_surveillance_records_assignment_id", "surveillance_records", ["assignment_id"])


def downgrade():
    raise RuntimeError("Downgrading would discard surveillance project links. Restore a backup instead.")
