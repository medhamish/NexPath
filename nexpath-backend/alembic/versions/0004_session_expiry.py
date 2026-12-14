"""Expire anonymous sessions after 90 days."""

from alembic import op
import sqlalchemy as sa


revision = "0004_session_expiry"
down_revision = "0003_interview_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE sessions SET expires_at = created_at + interval '90 days'")
    op.alter_column("sessions", "expires_at", nullable=False)
    op.create_index("ix_sessions_expires_at", "sessions", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_sessions_expires_at", table_name="sessions")
    op.drop_column("sessions", "expires_at")
