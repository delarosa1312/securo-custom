"""installment settlement and stopped detected payments (#121)

Revision ID: f009
Revises: f008

Additive. `recognized_installment_series` gains `settled_at` (null: not settled) and `known_total` (the total the user gave, null: none), set when the user marks a
recognized purchase as paid off; the forecast then projects no more parcels of it. A new table lists detected
patterns the user stopped projecting, one row per (workspace, pattern key, direction); the history, the other
patterns and every transaction stay as they are.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f009"
down_revision = "f008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("recognized_installment_series", sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("recognized_installment_series", sa.Column("known_total", sa.Numeric(15, 2), nullable=True))
    op.create_table(
        "suppressed_detected_patterns",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("normalized_key", sa.String(255), nullable=False),
        sa.Column("direction", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("workspace_id", "normalized_key", "direction", name="uq_suppressed_detected_pattern"),
    )
    op.create_index("ix_suppressed_detected_patterns_workspace_id", "suppressed_detected_patterns", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_suppressed_detected_patterns_workspace_id", table_name="suppressed_detected_patterns")
    op.drop_table("suppressed_detected_patterns")
    op.drop_column("recognized_installment_series", "known_total")
    op.drop_column("recognized_installment_series", "settled_at")
