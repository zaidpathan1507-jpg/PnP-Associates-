"""Activate legacy assessor signups after removing approval."""
from alembic import op

revision = "0012_immediate_assessor_signup"
down_revision = "0011_workspace_controls"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        WITH updated AS (
            UPDATE users AS pending
            SET registration_pending = FALSE,
                active = NOT EXISTS (
                    SELECT 1
                    FROM users AS existing
                    WHERE existing.id <> pending.id AND lower(existing.email) = lower(pending.email)
                )
            WHERE pending.registration_pending
            RETURNING pending.id, pending.active
        )
        INSERT INTO activity_logs (id, action, entity_type, entity_id, details)
        SELECT gen_random_uuid(),
               CASE WHEN active THEN 'assessor.signup_activated' ELSE 'assessor.signup_email_conflict' END,
               'assessor', id, jsonb_build_object('active', active)
        FROM updated
    """)


def downgrade():
    raise RuntimeError("The previous approval state cannot be restored automatically.")
