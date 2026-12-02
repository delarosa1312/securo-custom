"""installment series recognized from imported rows (#28)

Revision ID: f005
Revises: f004

Additive: one new table, no upstream row changes. A row in `recognized_installment_series` marks a series id the
user applied from the "Recognize installments" preview: its rows keep the count and total recognition stored
(the purchase as the export described it, parcels not imported included), and the series can be undone. An undo keeps
the row with `undone_at` set, as the trace of what was applied and reverted.

Downgrade undoes every series still recognized before dropping the table (#86): without the table those rows would
read as ordinary series whose count and total upstream recomputes, and after a later upgrade they could neither be
undone nor proposed again. Cleared, they are candidates again and re-applying is one click per purchase.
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
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("workspace_id", "series_id", name="uq_recognized_installment_series"),
    )
    op.create_index(
        "ix_recognized_installment_series_workspace_id",
        "recognized_installment_series",
        ["workspace_id"],
    )


def downgrade() -> None:
    # No `undone_at` test: an undone series' rows were cleared already, and the clause would fail on a database that
    # ran #28's first version of this file, which had no such column.
    op.execute(
        """
        UPDATE transactions AS t
        SET installment_number = NULL,
            total_installments = NULL,
            installment_total_amount = NULL,
            installment_series_id = NULL
        FROM recognized_installment_series AS r
        WHERE r.workspace_id = t.workspace_id
          AND r.series_id = t.installment_series_id
        """
    )
    op.drop_index(
        "ix_recognized_installment_series_workspace_id", table_name="recognized_installment_series"
    )
    op.drop_table("recognized_installment_series")
