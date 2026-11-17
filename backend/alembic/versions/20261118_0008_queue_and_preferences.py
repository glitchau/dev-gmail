"""the task queue and the owner's preferences

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-18 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "preferences",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("queue_paused", sa.Boolean(), nullable=False),
        sa.Column("sync_interval_hours", sa.Integer(), nullable=True),
        sa.Column("ai_paused", sa.Boolean(), nullable=False),
        sa.Column("ai_paused_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ai_window_enabled", sa.Boolean(), nullable=False),
        sa.Column("ai_window_start", sa.Integer(), nullable=False),
        sa.Column("ai_window_end", sa.Integer(), nullable=False),
        sa.Column("ai_window_tz", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "queued_tasks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column(
            "params",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_queued_tasks_status", "queued_tasks", ["status"])
    op.create_index("ix_queued_tasks_position", "queued_tasks", ["position"])


def downgrade() -> None:
    op.drop_index("ix_queued_tasks_position", table_name="queued_tasks")
    op.drop_index("ix_queued_tasks_status", table_name="queued_tasks")
    op.drop_table("queued_tasks")
    op.drop_table("preferences")
