"""#122 (D-043): category usage with what depends on it, a merge preview, merge that archives instead of deleting,
and the two guards the upstream merge (delete with a destination) lacked.

- Usage lists, per category, what points at it: transactions (also through split lines), budgets, recurring schedules,
  provisions, recurring split lines, rules that assign it and forecast exclusions. ``unused`` means none of them.
- A merge moves every one of those to the destination (upstream's ``_transfer_category_references`` plus the
  forecast exclusions, which upstream never repointed: they cascaded away with the deleted category, #122).
  The default keeps the source as a hidden (archived) category, so nothing is deleted and it can be shown again.
- A provision is never moved into a category treated as a transfer or ignored: its spending would not be counted.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.fork.models import ForecastCategoryExclusion
from app.models.budget import Budget
from app.models.category import Category
from app.models.recurring_transaction import RecurringTransaction
from app.models.recurring_transaction_category_line import RecurringTransactionCategoryLine
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.models.transaction_category_line import TransactionCategoryLine


class CategoryNotFound(ValueError):
    """Either id is not a category of this workspace (REST answers 404)."""


def _cs():
    from app.services import category_service  # category_service imports this module

    return category_service

PROVISION_TO_NON_SPENDING = (
    "A provision uses this category, and the destination is treated as a transfer or ignored: its spending would "
    "not be counted. Choose another destination or change the provision first."
)
PROVISION_FLAGS = (
    "A provision counts spending in this category: it cannot be treated as a transfer or ignored while a provision "
    "uses it. Change or remove the provision first."
)
SAME = "A category cannot be merged into itself."
NOT_FOUND = "Category not found."
ALREADY_MERGED = "This category is already merged and archived: nothing is left to move."

_KEYS = ("transactions", "split_transactions", "budgets", "recurring", "provisions", "recurring_lines", "rules",
         "forecast_exclusions")


async def _grouped(session: AsyncSession, query) -> dict[uuid.UUID, int]:
    return {category_id: int(count) for category_id, count in (await session.execute(query)).all() if category_id}


async def usage_overview(session: AsyncSession, workspace_id: uuid.UUID, unused_only: bool = False) -> list[dict[str, Any]]:
    """Every category of the workspace with what points at it. Reads only."""
    cats = (await session.execute(
        select(Category).where(Category.workspace_id == workspace_id).order_by(Category.name, Category.id)
    )).scalars().all()
    tx = await _grouped(session, select(Transaction.category_id, func.count()).where(
        Transaction.workspace_id == workspace_id, Transaction.category_id.is_not(None)).group_by(Transaction.category_id))
    split = await _grouped(session, select(
        TransactionCategoryLine.category_id, func.count(func.distinct(TransactionCategoryLine.transaction_id))
    ).where(TransactionCategoryLine.workspace_id == workspace_id).group_by(TransactionCategoryLine.category_id))
    budgets = await _grouped(session, select(Budget.category_id, func.count()).where(
        Budget.workspace_id == workspace_id).group_by(Budget.category_id))
    recurring = await _grouped(session, select(RecurringTransaction.category_id, func.count()).where(
        RecurringTransaction.workspace_id == workspace_id, RecurringTransaction.category_id.is_not(None),
        RecurringTransaction.is_provision.is_not(True),
    ).group_by(RecurringTransaction.category_id))
    provisions = await _grouped(session, select(RecurringTransaction.category_id, func.count()).where(
        RecurringTransaction.workspace_id == workspace_id, RecurringTransaction.category_id.is_not(None),
        RecurringTransaction.is_provision.is_(True),
    ).group_by(RecurringTransaction.category_id))
    rec_lines = await _grouped(session, select(
        RecurringTransactionCategoryLine.category_id,
        func.count(func.distinct(RecurringTransactionCategoryLine.recurring_transaction_id)),
    ).where(RecurringTransactionCategoryLine.workspace_id == workspace_id).group_by(
        RecurringTransactionCategoryLine.category_id))
    exclusions = await _grouped(session, select(ForecastCategoryExclusion.category_id, func.count()).where(
        ForecastCategoryExclusion.workspace_id == workspace_id).group_by(ForecastCategoryExclusion.category_id))
    rules: dict[uuid.UUID, int] = {}
    for rule in (await session.execute(select(Rule).where(Rule.workspace_id == workspace_id))).scalars().all():
        for action in rule.actions or []:
            if action.get("op") == "set_category":
                try:
                    target = uuid.UUID(str(action.get("value")))
                except ValueError:
                    continue
                rules[target] = rules.get(target, 0) + 1
    out = []
    for cat in cats:
        counts = {
            "transactions": tx.get(cat.id, 0), "split_transactions": split.get(cat.id, 0),
            "budgets": budgets.get(cat.id, 0), "recurring": recurring.get(cat.id, 0),
            "provisions": provisions.get(cat.id, 0), "recurring_lines": rec_lines.get(cat.id, 0),
            "rules": rules.get(cat.id, 0), "forecast_exclusions": exclusions.get(cat.id, 0),
        }
        unused = not any(counts.values())
        if unused_only and not unused:
            continue
        out.append({
            "id": str(cat.id), "name": cat.name, "group_id": str(cat.group_id) if cat.group_id else None,
            "is_system": bool(cat.is_system), "is_hidden": bool(cat.is_hidden),
            "treat_as_transfer": bool(cat.treat_as_transfer), "is_ignored": bool(cat.is_ignored),
            **counts, "unused": unused,
        })
    return out


async def _pair(session: AsyncSession, workspace_id: uuid.UUID, source_id: uuid.UUID, target_id: uuid.UUID):
    if source_id == target_id:
        raise _cs().CategoryTransferError(SAME)
    source = await _cs().get_category(session, source_id, workspace_id)
    target = await _cs().get_category(session, target_id, workspace_id)
    if source is None or target is None:
        raise CategoryNotFound(NOT_FOUND)
    return source, target


async def _has_provision(session: AsyncSession, workspace_id: uuid.UUID, category_id: uuid.UUID) -> bool:
    found = await session.scalar(select(RecurringTransaction.id).where(
        RecurringTransaction.workspace_id == workspace_id, RecurringTransaction.category_id == category_id,
        RecurringTransaction.is_provision.is_(True),  # deleted ones too: restoring one must not break the guard
    ).limit(1))
    return found is not None


async def guard_provisions(
    session: AsyncSession, workspace_id: uuid.UUID, category_id: uuid.UUID, destination: Category
) -> None:
    """Hook in upstream's reference transfer: a provision does not move into a transfer or ignored category."""
    if (destination.treat_as_transfer or destination.is_ignored) and await _has_provision(
        session, workspace_id, category_id
    ):
        raise _cs().CategoryTransferError(PROVISION_TO_NON_SPENDING)


async def refuse_provision_flags(
    session: AsyncSession, workspace_id: uuid.UUID, category: Category, changes: dict[str, Any]
) -> None:
    """Hook in upstream's category update: a category a provision counts cannot become a transfer or ignored."""
    turning = (changes.get("treat_as_transfer") is True and not category.treat_as_transfer) or (
        changes.get("is_ignored") is True and not category.is_ignored
    )
    if turning and await _has_provision(session, workspace_id, category.id):
        raise _cs().CategoryVisibilityError(PROVISION_FLAGS)


async def repoint_exclusions(
    session: AsyncSession, workspace_id: uuid.UUID, category_id: uuid.UUID, destination_id: uuid.UUID
) -> None:
    """Forecast exclusions follow a merge (#122): the source's moves to the destination, or is dropped when the
    destination already has one. Upstream's merge left it to cascade away with the deleted category."""
    mine = await session.scalar(select(ForecastCategoryExclusion.id).where(
        ForecastCategoryExclusion.workspace_id == workspace_id, ForecastCategoryExclusion.category_id == category_id))
    if mine is None:
        return
    there = await session.scalar(select(ForecastCategoryExclusion.id).where(
        ForecastCategoryExclusion.workspace_id == workspace_id, ForecastCategoryExclusion.category_id == destination_id))
    if there is None:
        await session.execute(update(ForecastCategoryExclusion).where(
            ForecastCategoryExclusion.id == mine).values(category_id=destination_id))
    else:
        await session.execute(delete(ForecastCategoryExclusion).where(ForecastCategoryExclusion.id == mine))


async def preview_merge(
    session: AsyncSession, workspace_id: uuid.UUID, source_id: uuid.UUID, target_id: uuid.UUID, archive: bool = True
) -> dict[str, Any]:
    """What merging moves, what is refused and why. Reads only."""
    source, target = await _pair(session, workspace_id, source_id, target_id)
    overview = {item["id"]: item for item in await usage_overview(session, workspace_id)}
    moves = {key: overview[str(source.id)][key] for key in _KEYS}
    blockers: list[str] = []
    try:
        await guard_provisions(session, workspace_id, source.id, target)
    except _cs().CategoryTransferError as exc:
        blockers.append(str(exc))
    if (target.is_ignored or target.is_hidden) and await _cs()._used_in_category_lines(
        session, workspace_id, source.id
    ):
        blockers.append("Transactions split across categories cannot move into an ignored or hidden category.")
    if (
        target.treat_as_transfer and not source.treat_as_transfer
        and await _cs()._used_in_card_credit_lines(session, workspace_id, source.id)
    ):
        blockers.append(_cs()._CARD_CREDIT_TRANSFER)
    notes = []
    if bool(source.treat_as_transfer) != bool(target.treat_as_transfer) or bool(source.is_ignored) != bool(target.is_ignored):
        notes.append("flags_differ")  # the moved spending is counted as the destination counts it
    excluded = {
        cid for (cid,) in (await session.execute(select(ForecastCategoryExclusion.category_id).where(
            ForecastCategoryExclusion.workspace_id == workspace_id,
            ForecastCategoryExclusion.category_id.in_([source.id, target.id])))).all()
    }
    if (source.id in excluded) != (target.id in excluded):
        notes.append("exclusion_differs")  # the merged spending follows the destination's exclusion
    return {
        "kind": "merge_categories",
        "source": {"id": str(source.id), "name": source.name},
        "target": {"id": str(target.id), "name": target.name},
        "moves": moves,
        "archive_source": archive,
        "blockers": blockers,
        "notes": notes,
        "apply_endpoint": "POST /api/categories/merge",
        "apply_body": {"source_id": str(source.id), "target_id": str(target.id), "archive": archive},
    }


async def apply_merge(
    session: AsyncSession, workspace_id: uuid.UUID, source_id: uuid.UUID, target_id: uuid.UUID, archive: bool = True
) -> dict[str, Any]:
    """Merge in one transaction. Archived (hidden) by default; ``archive=False`` deletes the source as upstream does."""
    planned = await preview_merge(session, workspace_id, source_id, target_id, archive)
    source_row, _ = await _pair(session, workspace_id, source_id, target_id)
    if source_row.is_hidden and not any(planned["moves"].values()):
        raise _cs().CategoryTransferError(ALREADY_MERGED)
    if planned["blockers"]:
        raise _cs().CategoryTransferError(planned["blockers"][0])
    if not archive:
        await _cs().delete_category(session, source_id, workspace_id, transfer_to_id=target_id)
        return {**planned, "applied": True, "deleted": True}
    try:
        source, _ = await _pair(session, workspace_id, source_id, target_id)
        await _cs()._transfer_category_references(session, workspace_id, source_id, target_id)
        source.is_hidden = True
        await session.commit()
    except BaseException:
        await session.rollback()
        raise
    return {**planned, "applied": True, "deleted": False}
