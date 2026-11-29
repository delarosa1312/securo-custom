"""discretionary estimate settings and exclusions (F-003)

Revision ID: f004
Revises: f003

Additive: three new tables, no upstream row changes. `forecast_settings` holds how a workspace's
spending estimate is made (no row = upstream's calculation); `forecast_category_exclusions` and
`forecast_transaction_exclusions` list what the estimate leaves out. A category or transaction
deleted later takes its exclusion with it.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f004"
down_revision = "f003"
branch_labels = None
depends_on = None


def _workspace_column() -> sa.Column:
    return sa.Column(
        "workspace_id",
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "forecast_settings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _workspace_column(),
        sa.Column("method", sa.String(length=20), nullable=False),
        sa.Column("lookback_months", sa.SmallInteger(), nullable=False),
        sa.Column("fixed_amount", sa.Numeric(precision=15, scale=2), nullable=True),
        sa.Column("fixed_currency", sa.String(length=3), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "method IN ('securo', 'mean', 'median', 'trimmed_mean', 'fixed', 'budgets')",
            name="ck_forecast_settings_method",
        ),
        sa.CheckConstraint("lookback_months BETWEEN 1 AND 24", name="ck_forecast_settings_lookback"),
        sa.UniqueConstraint("workspace_id", name="uq_forecast_settings_workspace"),
    )
    op.create_table(
        "forecast_category_exclusions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _workspace_column(),
        sa.Column(
            "category_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("categories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _created_at(),
        sa.UniqueConstraint("workspace_id", "category_id", name="uq_forecast_category_exclusion"),
    )
    op.create_index(
        "ix_forecast_category_exclusions_workspace_id",
        "forecast_category_exclusions",
        ["workspace_id"],
    )
    op.create_table(
        "forecast_transaction_exclusions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _workspace_column(),
        sa.Column(
            "transaction_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _created_at(),
        sa.UniqueConstraint("transaction_id", name="uq_forecast_transaction_exclusion"),
    )
    op.create_index(
        "ix_forecast_transaction_exclusions_workspace_id",
        "forecast_transaction_exclusions",
        ["workspace_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_forecast_transaction_exclusions_workspace_id",
        table_name="forecast_transaction_exclusions",
    )
    op.drop_table("forecast_transaction_exclusions")
    op.drop_index(
        "ix_forecast_category_exclusions_workspace_id", table_name="forecast_category_exclusions"
    )
    op.drop_table("forecast_category_exclusions")
    op.drop_table("forecast_settings")
