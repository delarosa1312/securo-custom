"""account icon and colour (#119): a visual identity for manual accounts

Revision ID: f008
Revises: f007

Additive. `accounts` gains nullable `icon` and `color`. Existing accounts read null and look as before; nothing is
backfilled and no balance or transaction is touched. Downgrade drops both columns.
"""

import sqlalchemy as sa
from alembic import op

revision = "f008"
down_revision = "f007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("icon", sa.String(50), nullable=True))
    op.add_column("accounts", sa.Column("color", sa.String(7), nullable=True))


def downgrade() -> None:
    op.drop_column("accounts", "color")
    op.drop_column("accounts", "icon")
