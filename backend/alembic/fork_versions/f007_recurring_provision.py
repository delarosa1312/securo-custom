"""recurring provision switch (#99): a schedule that counts only what is left of its month

Revision ID: f007
Revises: f006

Additive. `recurring_transactions` gains `is_provision` (not null, default false). Existing schedules read
false and behave as before; nothing is converted.
"""

import sqlalchemy as sa
from alembic import op

revision = "f007"
down_revision = "f006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "recurring_transactions",
        sa.Column("is_provision", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("recurring_transactions", "is_provision")
