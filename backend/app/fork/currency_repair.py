"""Repair command for primary currency per workspace (fork #151, D-048).

    python -m app.cli repair-workspace-currency [--email <e>] [--set <workspace id>=<CUR>]... [--apply]

Dry run by default: it prints, for each user and workspace, the currency resolved
now, the workspace's `default_currency`, and what a restamp in the currency it
would have (with the `--set` values applied) would change, then rolls back.
`--set` records a workspace's currency for that workspace's members and never
infers one for a workspace it was not given. `--apply` writes only the named
workspaces, in one transaction per user, and is idempotent: the second run finds
nothing left to change. Native amounts, `amount_account`, typed conversions and
manual rates are never written (the restamp only writes `amount_primary` and
`fx_rate_used`).
"""
from __future__ import annotations

import sys
import uuid
from decimal import Decimal

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.currency import supported_currency_codes
from app.core.database import async_session_maker
from app.core.row_security import workspace_makers
from app.fork.workspace_currency import currency_in, with_workspace_currency
from app.models.asset import Asset
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember

USAGE = (
    "Usage: python -m app.cli repair-workspace-currency [--email <email>] "
    "[--set <workspace id>=<CUR>]... [--apply]"
)
UNRESOLVED_SHOWN = 10


def parse_args(argv: list[str]) -> tuple[str | None, dict[uuid.UUID, str], bool]:
    email: str | None = None
    sets: dict[uuid.UUID, str] = {}
    apply = False
    it = iter(argv)
    for arg in it:
        if arg == "--apply":
            apply = True
        elif arg == "--email":
            email = next(it, None)
            if not email:
                raise ValueError("--email needs a value")
        elif arg == "--set":
            value = next(it, "")
            workspace, _, code = value.partition("=")
            try:
                workspace_id = uuid.UUID(workspace)
            except ValueError:
                raise ValueError(f"--set needs <workspace id>=<CUR>, got '{value}'") from None
            code = code.strip().upper()
            if code not in supported_currency_codes():
                raise ValueError(f"--set needs a supported currency code, got '{value}'")
            sets[workspace_id] = code
        else:
            raise ValueError(f"unknown argument '{arg}'")
    if apply and not sets:
        raise ValueError("--apply needs at least one --set: only named workspaces are written")
    return email, sets, apply


async def _sum_primary(session, user_id, workspace_id) -> Decimal:
    total = await session.scalar(
        select(func.coalesce(func.sum(Transaction.amount_primary), 0)).where(
            Transaction.user_id == user_id, Transaction.workspace_id == workspace_id
        )
    )
    return Decimal(str(total or 0))


async def _unresolved(session, user_id, workspace_id, currency) -> list[uuid.UUID]:
    rows = await session.execute(
        select(Transaction.id).where(
            Transaction.user_id == user_id,
            Transaction.workspace_id == workspace_id,
            Transaction.amount_primary.is_(None),
            func.upper(Transaction.currency) != currency,
        )
    )
    return list(rows.scalars())


async def _repair_user(session, user: User, sets: dict[uuid.UUID, str], apply: bool) -> None:
    from app.services.primary_restamp_service import (
        fetch_missing_today_rates,
        restamp_workspace_primary_amounts,
    )

    memberships = (
        await session.execute(
            select(WorkspaceMember.workspace_id).where(WorkspaceMember.user_id == user.id)
        )
    ).scalars().all()
    row_workspaces: set[uuid.UUID] = set()
    for model in (Transaction, RecurringTransaction, Asset):
        found = await session.execute(select(model.workspace_id).where(model.user_id == user.id).distinct())
        row_workspaces.update(w for w in found.scalars() if w is not None)
    workspaces = sorted({*memberships, *row_workspaces}, key=str)
    named = [ws for ws in workspaces if ws in sets]
    print(f"user {user.email}")

    if apply:
        # Fetching today's quotes commits, so it runs before any write.
        for ws in named:
            await fetch_missing_today_rates(session, user.id, sets[ws])

    outer = await session.begin_nested() if not apply else None
    try:
        for ws in workspaces:
            workspace = await session.get(Workspace, ws)
            now = currency_in(user, ws)
            target = sets.get(ws, now)
            label = f"  workspace {ws} ({workspace.name if workspace else '?'})"
            print(label)
            print(f"    resolved currency now: {now}")
            print(f"    workspace default_currency: {workspace.default_currency if workspace else '?'}")
            if ws in sets:
                print(f"    --set currency: {sets[ws]}")
            elif workspace is not None and workspace.default_currency != now:
                print("    note: the two differ; pass --set to name the right one")
            if apply and ws not in sets:
                print("    not named: left untouched")
                continue
            before = await _sum_primary(session, user.id, ws)
            if ws in sets:
                user.preferences = with_workspace_currency(user.preferences, ws, target)
                session.add(user)
            stats = await restamp_workspace_primary_amounts(session, user, ws)
            await session.flush()
            after = await _sum_primary(session, user.id, ws)
            unresolved = await _unresolved(session, user.id, ws, target)
            verb = "changed" if apply else "would change"
            print(f"    {verb}: {stats.transactions} transactions, {stats.recurring} recurring, {stats.assets} assets")
            print(f"    transfer pairs restored: {stats.pairs}")
            print(f"    sum of amount_primary: before {before}, after {after} ({target})")
            print(f"    unconverted rows: {len(unresolved)}")
            for tx_id in unresolved[:UNRESOLVED_SHOWN]:
                print(f"      {tx_id}")
            if len(unresolved) > UNRESOLVED_SHOWN:
                print(f"      ... and {len(unresolved) - UNRESOLVED_SHOWN} more")
    finally:
        if outer is not None:
            await outer.rollback()
    if apply:
        await session.commit()


async def run(argv: list[str]) -> None:
    try:
        email, sets, apply = parse_args(argv)
    except ValueError as error:
        print(f"Error: {error}")
        print(USAGE)
        sys.exit(1)
    if not apply:
        print("DRY RUN reads stored rates only: a currency never fetched shows as unconverted here and is fetched by --apply")
    print(("APPLY" if apply else "DRY RUN (nothing is written)") + f"; default currency {get_settings().default_currency}")
    from app.core.app_clock import use_timezone

    for maker in await workspace_makers(async_session_maker):
        async with maker() as session, use_timezone(session, fresh=True):
            stmt = select(User)
            if email is not None:
                stmt = stmt.where(User.email == email)
            users = (await session.execute(stmt.order_by(User.email))).scalars().all()
            if email is not None and not users:
                print(f"Error: no user with email '{email}'.")
                sys.exit(1)
            for user in users:
                await _repair_user(session, user, sets, apply)
