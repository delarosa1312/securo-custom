"""Fork tables (Securo Custom). Columns on upstream rows stay on their upstream model."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.core.database import Base

OCCURRENCE_STATES = ("generated", "skipped", "overridden")


class RecurringOccurrence(Base):
    """One occurrence of a recurring schedule that has been dealt with (F-004, fork migration f002).

    The unique key makes writing the same occurrence twice impossible, whoever runs generation.
    `occurrence_date` is the nominal date (before the weekend adjustment), the date the schedule's
    pointer walks. F-004 writes only `generated`; `skipped` and `overridden` are for #7.
    """

    __tablename__ = "recurring_occurrences"
    __table_args__ = (
        UniqueConstraint(
            "recurring_transaction_id", "occurrence_date", name="uq_recurring_occurrence"
        ),
        CheckConstraint(
            "state IN ('generated', 'skipped', 'overridden')",
            name="ck_recurring_occurrences_state",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    recurring_transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("recurring_transactions.id", ondelete="CASCADE")
    )
    occurrence_date: Mapped[date] = mapped_column(Date)
    state: Mapped[str] = mapped_column(String(20), default="generated")
    # The row written for it (the source leg of a transfer); null when it was skipped or the
    # row was deleted later.
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ForecastSettings(Base):
    """How the discretionary estimate is made, one row per workspace (F-003, fork migration f004).

    No row means upstream's calculation (`securo`). `fixed_amount` is in `fixed_currency`.
    """

    __tablename__ = "forecast_settings"
    __table_args__ = (
        CheckConstraint(
            "method IN ('securo', 'mean', 'median', 'trimmed_mean', 'fixed', 'budgets')",
            name="ck_forecast_settings_method",
        ),
        CheckConstraint("lookback_months BETWEEN 1 AND 24", name="ck_forecast_settings_lookback"),
        UniqueConstraint("workspace_id", name="uq_forecast_settings_workspace"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE")
    )
    method: Mapped[str] = mapped_column(String(20), default="securo")
    lookback_months: Mapped[int] = mapped_column(SmallInteger, default=6)
    fixed_amount: Mapped[Decimal | None] = mapped_column(Numeric(precision=15, scale=2), nullable=True)
    fixed_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ForecastCategoryExclusion(Base):
    """A category whose spending the estimate leaves out (F-003). Reports and the category stay as they are."""

    __tablename__ = "forecast_category_exclusions"
    __table_args__ = (
        UniqueConstraint("workspace_id", "category_id", name="uq_forecast_category_exclusion"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("categories.id", ondelete="CASCADE")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ForecastTransactionExclusion(Base):
    """A transaction the estimate leaves out, an exceptional expense (F-003). The transaction row never changes."""

    __tablename__ = "forecast_transaction_exclusions"
    __table_args__ = (
        UniqueConstraint("transaction_id", name="uq_forecast_transaction_exclusion"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("transactions.id", ondelete="CASCADE")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RecognizedInstallmentSeries(Base):
    """A series the user applied from the "Recognize installments" preview (#28, fork migration f005).

    Its rows keep the count and total recognition stored, as a bank series does: the export names the purchase's
    count, and parcels that were never imported must not shrink it. An undo sets `undone_at` and keeps the row as the
    trace (#86); only rows with `undone_at` empty count as recognized.
    """

    __tablename__ = "recognized_installment_series"
    __table_args__ = (UniqueConstraint("workspace_id", "series_id", name="uq_recognized_installment_series"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    series_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    undone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # #121 (f009): the user marked the purchase paid off; the forecast projects no more parcels of it.
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # #121: the purchase total the user gave; the remaining is that total less the payments recorded.
    known_total: Mapped[Decimal | None] = mapped_column(Numeric(precision=15, scale=2), nullable=True)


class SuppressedDetectedPattern(Base):
    """A pattern detected from history that the user stopped projecting (#121, f009). History is untouched."""

    __tablename__ = "suppressed_detected_patterns"
    __table_args__ = (
        UniqueConstraint("workspace_id", "normalized_key", "direction", name="uq_suppressed_detected_pattern"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    normalized_key: Mapped[str] = mapped_column(String(255))
    direction: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
