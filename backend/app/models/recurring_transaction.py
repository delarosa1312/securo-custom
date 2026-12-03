import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import false, func

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.account import Account
    from app.models.category import Category
    from app.models.recurring_transaction_category_line import RecurringTransactionCategoryLine
    from app.models.transaction import Transaction
    from app.models.user import User


class RecurringTransaction(Base):
    __tablename__ = "recurring_transactions"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "user_id",
            "description",
            "frequency",
            "start_date",
            name="uq_recurring_tx",
        ),
        CheckConstraint(
            "weekend_adjustment IN ('none', 'previous_friday', 'next_monday')",
            name="ck_recurring_transactions_weekend_adjustment",
        ),
        CheckConstraint('"interval" BETWEEN 1 AND 24', name="ck_recurring_transactions_interval"),  # fork #88
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    account_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=True
    )
    category_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("categories.id"), nullable=True
    )
    # Fork F-004: set, the schedule is a transfer from account_id to this account
    # (destination_amount only when the two currencies differ). Fork migration f002.
    destination_account_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=True
    )
    destination_amount: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=15, scale=2), nullable=True
    )
    # Fork F-005 (migration f003): the schedule a "from this date on" change continues, and the
    # recoverable deletion (inactive while deleted; restore gives back active_before_delete).
    predecessor_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("recurring_transactions.id", ondelete="SET NULL"), nullable=True
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    active_before_delete: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    # Fork #99 (migration f007): never generated; each occurrence counts what its month has left.
    is_provision: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Fork #121 (migration f010): null or false counts the exact category; true counts the whole category group.
    provision_include_group: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    description: Mapped[str] = mapped_column(String(500))
    amount: Mapped[Decimal] = mapped_column(Numeric(precision=15, scale=2))
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    type: Mapped[str] = mapped_column(String(10))  # debit, credit
    frequency: Mapped[str] = mapped_column(
        String(20)
    )  # weekly, biweekly, monthly, quarterly, semiannual, yearly
    weekend_adjustment: Mapped[str] = mapped_column(
        String(20), default="none", server_default="none"
    )
    day_of_month: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Fork #88 (migration f006): every N frequency units; 1 is upstream's schedule.
    interval: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # When True (the default), generate_pending materializes this bill's due
    # occurrences into real transactions. When False, no placeholder is written
    # and the bill is only shown as a projection until the actual charge is
    # matched to it (e.g. from bank sync). Either way, incoming real
    # transactions are linked back to the bill to avoid duplicates.
    auto_generate: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    next_occurrence: Mapped[date] = mapped_column(Date)
    amount_primary: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=15, scale=2), nullable=True
    )
    fx_rate_used: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(precision=20, scale=10), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # True while the amount is split across several categories, kept in
    # `category_lines`; `category_id` is then null. Every generated
    # occurrence starts with the same split.
    has_category_lines: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )

    user: Mapped["User"] = relationship()
    account: Mapped[Optional["Account"]] = relationship(foreign_keys=[account_id])
    category: Mapped[Optional["Category"]] = relationship()
    transactions: Mapped[list["Transaction"]] = relationship(
        back_populates="recurring_transaction"
    )
    category_lines: Mapped[list["RecurringTransactionCategoryLine"]] = relationship(
        back_populates="recurring_transaction",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="RecurringTransactionCategoryLine.position",
        lazy="selectin",
    )
