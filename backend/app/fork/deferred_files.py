"""#27: the storage files of rows deleted inside a larger database transaction go only after it commits.

Upstream's ``bulk_delete_transactions`` deletes the attachment files first and then the rows, then commits; a payoff
runs it with its commit turned into a flush and commits once at the end. A payoff that then aborts would bring the rows
back without their files. Inside ``deferred()`` the files are only collected, and the caller deletes them after its
commit; on a failed commit the rows and their files stay as they were.
"""

import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from contextvars import ContextVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

_pending: ContextVar[list[str] | None] = ContextVar("fork_deferred_files", default=None)


async def cleanup_attachment_files(session: AsyncSession, transaction_ids: list[uuid.UUID]) -> None:
    """Upstream's cleanup, or, inside ``deferred()``, the storage keys kept for after the commit."""
    from app.models.transaction_attachment import TransactionAttachment
    from app.services import attachment_service

    pending = _pending.get()
    if pending is None:
        await attachment_service.cleanup_attachment_files(session, transaction_ids)
        return
    if not transaction_ids:
        return
    found = await session.execute(
        select(TransactionAttachment.storage_key).where(TransactionAttachment.transaction_id.in_(transaction_ids))
    )
    pending.extend(found.scalars().all())


@asynccontextmanager
async def deferred() -> AsyncGenerator[list[str]]:
    keys: list[str] = []
    token = _pending.set(keys)
    try:
        yield keys
    finally:
        _pending.reset(token)


async def delete_files(keys: list[str]) -> None:
    """Best effort, as upstream's cleanup: a file already gone is not an error."""
    from app.services import attachment_service

    if not keys:
        return
    storage = attachment_service.get_storage_provider()
    for key in keys:
        try:
            await storage.delete(key)
        except Exception:
            pass
