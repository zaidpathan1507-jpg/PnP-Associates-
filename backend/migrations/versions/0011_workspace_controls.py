"""Add single-use password reset tokens and audit lookup indexes."""
from alembic import op

revision = "0011_workspace_controls"
down_revision = "0010_configurable_invoices"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE password_reset_tokens (
            token_hash varchar(64) PRIMARY KEY,
            account_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at timestamptz NOT NULL
        );
        CREATE INDEX ix_password_reset_tokens_account_id ON password_reset_tokens(account_id);
        CREATE INDEX ix_password_reset_tokens_expires_at ON password_reset_tokens(expires_at);
        CREATE INDEX ix_login_limits_window ON login_limits("window");
        CREATE INDEX ix_activity_logs_action_time ON activity_logs(action, occurred_at DESC);
    """)


def downgrade():
    op.execute("""
        DROP INDEX ix_activity_logs_action_time;
        DROP INDEX ix_login_limits_window;
        DROP TABLE password_reset_tokens;
    """)
