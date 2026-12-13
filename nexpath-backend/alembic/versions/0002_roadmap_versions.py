"""Add persistent roadmap versions, steps, completion, and calendar task records."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0002_roadmap_versions"
down_revision = "0001_initial_state"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "roadmap_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("role_id", sa.String(length=80), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "role_id", "version", name="uq_roadmap_version"),
    )
    op.create_index("ix_roadmap_plans_session_id", "roadmap_plans", ["session_id"])
    op.create_table(
        "roadmap_steps",
        sa.Column("plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("step_id", sa.String(length=100), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("completed", sa.Boolean(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["plan_id"], ["roadmap_plans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("plan_id", "step_id"),
    )
    op.create_table(
        "calendar_tasks",
        sa.Column("session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("task_id", sa.String(length=80), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("roadmap_plan_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("roadmap_step_id", sa.String(length=100), nullable=True),
        sa.Column("completed", sa.Boolean(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["roadmap_plan_id"], ["roadmap_plans.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("session_id", "task_id"),
    )


def downgrade() -> None:
    op.drop_table("calendar_tasks")
    op.drop_table("roadmap_steps")
    op.drop_index("ix_roadmap_plans_session_id", table_name="roadmap_plans")
    op.drop_table("roadmap_plans")
