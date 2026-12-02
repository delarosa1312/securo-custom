"""installment series recognized from imported rows (#28)

Revision ID: f005
Revises: f004

Additive: one new table, no upstream row changes. A row in `recognized_installment_series` marks a series id the
user applied from the "Recognize installments" preview: its rows keep the count and total recognition stored
(the purchase as the export described it, parcels not imported included), and the series can be undone.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f005"
down_revision = "f004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recognized_installment_series",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("series_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.UniqueConstraint("workspace_id", "series_id", name="uq_recognized_installment_series"),
    )
    op.create_index(
        "ix_recognized_installment_series_workspace_id",
        "recognized_installment_series",
        ["workspace_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_recognized_installment_series_workspace_id", table_name="recognized_installment_series"
    )
    op.drop_table("recognized_installment_series")
