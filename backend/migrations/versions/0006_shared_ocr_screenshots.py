"""Allow a verified screenshot to be the original for several records."""
from alembic import op
import sqlalchemy as sa

revision = "0006_shared_ocr_screenshots"
down_revision = "0005_assessor_project_records"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "surveillance_screenshot_links",
        sa.Column("record_id", sa.Uuid(), sa.ForeignKey("surveillance_records.id", ondelete="RESTRICT", onupdate="RESTRICT"), primary_key=True),
        sa.Column("screenshot_id", sa.Uuid(), sa.ForeignKey("uploaded_screenshots.id", ondelete="RESTRICT", onupdate="RESTRICT"), primary_key=True),
    )
    op.create_index("ix_surveillance_screenshot_links_screenshot_id", "surveillance_screenshot_links", ["screenshot_id"])
    op.execute("INSERT INTO surveillance_screenshot_links (record_id, screenshot_id) SELECT surveillance_id, id FROM uploaded_screenshots")
    op.drop_constraint("fk_surveillance_original_screenshot", "surveillance_records", type_="foreignkey")
    op.create_foreign_key(
        "fk_surveillance_original_screenshot", "surveillance_records", "surveillance_screenshot_links",
        ["id", "original_screenshot_id"], ["record_id", "screenshot_id"], ondelete="RESTRICT", onupdate="RESTRICT",
    )
    op.alter_column("surveillance_records", "company", existing_type=sa.String(200), nullable=True)


def downgrade():
    raise RuntimeError("Downgrading would discard shared screenshot links. Restore a backup instead.")
