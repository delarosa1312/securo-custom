"""recurring every N periods (#88): an interval on recurring schedules

Revision ID: f006
Revises: f005

Additive. `recurring_transactions` gains `interval` (every N frequency units, 1 to 24): a yearly
schedule with interval 2 repeats every two years. Existing schedules get 1 and behave as before.
"""

import sqlalchemy as sa
from alembic import op

revision = "f006"
down_revision = "f005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "recurring_transactions",
        sa.Column("interval", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_check_constraint(
        "ck_recurring_transactions_interval",
        "recurring_transactions",
        sa.column("interval").between(1, 24),
    )


def downgrade() -> None:
    op.drop_constraint("ck_recurring_transactions_interval", "recurring_transactions", type_="check")
    op.drop_column("recurring_transactions", "interval")
