"""archive jobs, archived messages and attachments

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-17 15:43:56.056560
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "archive_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("label_name", sa.String(length=100), nullable=False),
        sa.Column(
            "gmail_ids",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("requested", sa.Integer(), nullable=False),
        sa.Column("done", sa.Integer(), nullable=False),
        sa.Column("skipped", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column("bytes", sa.BigInteger(), nullable=False),
        sa.Column(
            "failures",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_archive_jobs")),
    )
    op.create_index(
        op.f("ix_archive_jobs_started_at"), "archive_jobs", ["started_at"], unique=False
    )
    op.create_table(
        "archived_messages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("gmail_id", sa.String(length=32), nullable=False),
        sa.Column("thread_id", sa.String(length=32), nullable=False),
        sa.Column("path", sa.String(length=300), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("from_name", sa.String(length=300), nullable=False),
        sa.Column("from_email", sa.String(length=320), nullable=False),
        sa.Column("from_domain", sa.String(length=255), nullable=False),
        sa.Column("to_addrs", sa.Text(), nullable=False),
        sa.Column("cc_addrs", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "label_ids",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "label_names",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("has_attachments", sa.Boolean(), nullable=False),
        sa.Column(
            "body_parts",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("rule_run_id", sa.Integer(), nullable=True),
        sa.Column("gmail_action", sa.String(length=16), nullable=False),
        sa.Column("gmail_action_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("restored_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("restored_gmail_id", sa.String(length=32), nullable=True),
        sa.Column("restored_how", sa.String(length=16), nullable=True),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["archive_jobs.id"],
            name=op.f("fk_archived_messages_job_id_archive_jobs"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["rule_run_id"],
            ["rule_runs.id"],
            name=op.f("fk_archived_messages_rule_run_id_rule_runs"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_archived_messages")),
        sa.UniqueConstraint("gmail_id", name=op.f("uq_archived_messages_gmail_id")),
        sa.UniqueConstraint("path", name=op.f("uq_archived_messages_path")),
    )
    op.create_index(
        op.f("ix_archived_messages_archived_at"), "archived_messages", ["archived_at"], unique=False
    )
    op.create_index(
        op.f("ix_archived_messages_from_domain"), "archived_messages", ["from_domain"], unique=False
    )
    op.create_index(
        op.f("ix_archived_messages_from_email"), "archived_messages", ["from_email"], unique=False
    )
    op.create_index(
        op.f("ix_archived_messages_job_id"), "archived_messages", ["job_id"], unique=False
    )
    op.create_index(
        op.f("ix_archived_messages_received_at"), "archived_messages", ["received_at"], unique=False
    )
    op.create_index(
        op.f("ix_archived_messages_rule_run_id"), "archived_messages", ["rule_run_id"], unique=False
    )
    op.create_table(
        "archived_attachments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("message_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("content_type", sa.String(length=200), nullable=False),
        sa.Column("content_id", sa.String(length=300), nullable=False),
        sa.Column("inline", sa.Boolean(), nullable=False),
        sa.Column("encoding", sa.String(length=32), nullable=False),
        sa.Column("offset_start", sa.BigInteger(), nullable=False),
        sa.Column("offset_end", sa.BigInteger(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["message_id"],
            ["archived_messages.id"],
            name=op.f("fk_archived_attachments_message_id_archived_messages"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_archived_attachments")),
    )
    op.create_index(
        op.f("ix_archived_attachments_message_id"),
        "archived_attachments",
        ["message_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_archived_attachments_message_id"), table_name="archived_attachments")
    op.drop_table("archived_attachments")
    op.drop_index(op.f("ix_archived_messages_rule_run_id"), table_name="archived_messages")
    op.drop_index(op.f("ix_archived_messages_received_at"), table_name="archived_messages")
    op.drop_index(op.f("ix_archived_messages_job_id"), table_name="archived_messages")
    op.drop_index(op.f("ix_archived_messages_from_email"), table_name="archived_messages")
    op.drop_index(op.f("ix_archived_messages_from_domain"), table_name="archived_messages")
    op.drop_index(op.f("ix_archived_messages_archived_at"), table_name="archived_messages")
    op.drop_table("archived_messages")
    op.drop_index(op.f("ix_archive_jobs_started_at"), table_name="archive_jobs")
    op.drop_table("archive_jobs")
