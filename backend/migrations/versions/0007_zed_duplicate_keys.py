"""Use the same normalized ZED ID for lookups and database uniqueness."""
from alembic import op
import sqlalchemy as sa

revision = "0007_zed_duplicate_keys"
down_revision = "0006_shared_ocr_screenshots"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(r"""
        CREATE FUNCTION pp_zed_id_key(raw_id text) RETURNS text
        LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
            SELECT regexp_replace(
                regexp_replace(
                    regexp_replace(translate(upper(raw_id), U&'\2010\2011\2012\2013\2014\2212', '------'),
                                   '^[[:space:]]+|[[:space:]]+$', '', 'g'),
                    '[[:space:]]*([/-])[[:space:]]*', '\1', 'g'),
                '^ZED(?:[-/]|[[:space:]]+)?([0-9][A-Z0-9/-]*)$', 'ZED-\1')
        $$
    """)
    op.add_column("surveillance_records", sa.Column("zed_id_key", sa.Text(),
                  sa.Computed("pp_zed_id_key(zed_id)", persisted=True), nullable=False))
    collision = op.get_bind().scalar(sa.text("""
        SELECT EXISTS (SELECT 1 FROM surveillance_records GROUP BY zed_id_key HAVING count(*) > 1)
    """))
    if collision:
        raise RuntimeError("Existing ZED IDs normalize to the same key. Resolve the original records before upgrading.")
    op.drop_index("uq_surveillance_zed_id_normalized", table_name="surveillance_records")
    op.create_index("uq_surveillance_zed_id_normalized", "surveillance_records", ["zed_id_key"], unique=True)


def downgrade():
    op.drop_index("uq_surveillance_zed_id_normalized", table_name="surveillance_records")
    op.create_index("uq_surveillance_zed_id_normalized", "surveillance_records",
                    [sa.text("upper(btrim(zed_id))")], unique=True)
    op.drop_column("surveillance_records", "zed_id_key")
    op.execute("DROP FUNCTION pp_zed_id_key(text)")
