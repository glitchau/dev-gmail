"""sent emails and their recipients

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-18 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column("is_sent", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "messages",
        sa.Column("recipients", sa.JSON().with_variant(postgresql.JSONB(), "postgresql")),
    )
    op.add_column(
        "messages",
        sa.Column("recipient_domains", sa.JSON().with_variant(postgresql.JSONB(), "postgresql")),
    )
    # Known from the labels already synced; the recipients come with the next sync (D-038).
    op.execute("""UPDATE messages SET is_sent = (label_ids::jsonb @> '["SENT"]'::jsonb)""")
    op.alter_column("messages", "is_sent", server_default=None)
    op.create_index(op.f("ix_messages_is_sent"), "messages", ["is_sent"])


def downgrade() -> None:
    op.drop_index(op.f("ix_messages_is_sent"), table_name="messages")
    op.drop_column("messages", "recipient_domains")
    op.drop_column("messages", "recipients")
    op.drop_column("messages", "is_sent")
