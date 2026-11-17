"""categories, classifications, worker tokens, unsubscribes, saved views

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-17 16:29:51.086364
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    categories = op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("hint", sa.String(length=300), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_categories")),
        sa.UniqueConstraint("key", name=op.f("uq_categories_key")),
    )
    op.create_table(
        "classifications",
        sa.Column("gmail_id", sa.String(length=32), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("list_version", sa.String(length=16), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("classified_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("gmail_id", name=op.f("pk_classifications")),
    )
    op.create_index(
        op.f("ix_classifications_category"), "classifications", ["category"], unique=False
    )
    op.create_index(
        op.f("ix_classifications_list_version"), "classifications", ["list_version"], unique=False
    )
    op.create_table(
        "saved_views",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column(
            "params",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_saved_views")),
    )
    op.create_index(op.f("ix_saved_views_kind"), "saved_views", ["kind"], unique=False)
    op.create_table(
        "unsubscribes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("from_email", sa.String(length=320), nullable=False),
        sa.Column("method", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_unsubscribes")),
        sa.UniqueConstraint("from_email", name=op.f("uq_unsubscribes_from_email")),
    )
    op.create_table(
        "worker_tokens",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen_ip", sa.String(length=64), nullable=True),
        sa.Column("last_model", sa.String(length=100), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_worker_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_worker_tokens_token_hash")),
    )

    # The starter list (D-021), as it was in phase 5; the owner edits it in Settings.
    op.bulk_insert(
        categories,
        [
            {"key": k, "name": n, "hint": h, "position": i}
            for i, (k, n, h) in enumerate(
                [
                    (
                        "job-advert",
                        "Job advert",
                        "Job alerts and vacancies from job boards, recruiters, LinkedIn",
                    ),
                    (
                        "newsletter",
                        "Newsletter",
                        "Regular newsletters, digests and blogs you subscribed to",
                    ),
                    (
                        "receipt",
                        "Receipt or invoice",
                        "Order confirmations, receipts, invoices, tax invoices",
                    ),
                    (
                        "bill",
                        "Bill",
                        "Bills and statements to pay: power, phone, internet, rates, insurance",
                    ),
                    (
                        "notification",
                        "Notification",
                        "Automatic alerts: security codes, account, delivery, app",
                    ),
                    ("promotion", "Promotion", "Sales, offers and marketing from shops and brands"),
                    ("travel", "Travel", "Bookings, tickets, itineraries, boarding passes"),
                    (
                        "personal",
                        "Personal",
                        "Written by a person to you: friends, family, work contacts",
                    ),
                ]
            )
        ],
    )


def downgrade() -> None:
    op.drop_table("worker_tokens")
    op.drop_table("unsubscribes")
    op.drop_index(op.f("ix_saved_views_kind"), table_name="saved_views")
    op.drop_table("saved_views")
    op.drop_index(op.f("ix_classifications_list_version"), table_name="classifications")
    op.drop_index(op.f("ix_classifications_category"), table_name="classifications")
    op.drop_table("classifications")
    op.drop_table("categories")
