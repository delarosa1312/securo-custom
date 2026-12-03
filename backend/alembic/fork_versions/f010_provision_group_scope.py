"""provision counts the whole category group (#121)

Revision ID: f010
Revises: f009

Additive. `recurring_transactions` gains `provision_include_group`, nullable: null or false keeps the provision on
its exact category (today's behavior, nothing is converted); true counts spending in every category of the same
group as the provision's category.
"""

import sqlalchemy as sa
from alembic import op

revision = "f010"
down_revision = "f009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("recurring_transactions", sa.Column("provision_include_group", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("recurring_transactions", "provision_include_group")
