"""#122 (D-043) routes: category usage, merge preview and merge, tag list, imported-tag migration. The MCP tools run the
same code (`app/fork/category_management.py`, `app/fork/tag_migration.py`)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_session
from app.core.workspace_context import WorkspaceContext, current_workspace, current_writable_workspace
from app.fork import category_management as management
from app.fork import tag_migration
from app.services import category_service

router = APIRouter(tags=["categories"])


class MergeRequest(BaseModel):
    source_id: uuid.UUID
    target_id: uuid.UUID
    # Archive (hide) the source, the default; false deletes it as upstream's delete with a destination does.
    archive: bool = True


class MigrateTagsRequest(BaseModel):
    transaction_ids: list[uuid.UUID] = Field(min_length=1, max_length=2000)


def _bad(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


def _missing(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.get("/api/categories/usage-overview")
async def usage_overview(
    unused_only: bool = Query(False),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> list[dict[str, Any]]:
    """Every category with what points at it; `unused_only` keeps those nothing points at."""
    return await management.usage_overview(session, ctx.workspace.id, unused_only)


@router.get("/api/categories/merge-preview")
async def merge_preview(
    source_id: uuid.UUID,
    target_id: uuid.UUID,
    archive: bool = Query(True),
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> dict[str, Any]:
    try:
        return await management.preview_merge(session, ctx.workspace.id, source_id, target_id, archive)
    except management.CategoryNotFound as exc:
        raise _missing(exc)
    except category_service.CategoryTransferError as exc:
        raise _bad(exc)


@router.post("/api/categories/merge")
async def merge(
    data: MergeRequest,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> dict[str, Any]:
    try:
        return await management.apply_merge(session, ctx.workspace.id, data.source_id, data.target_id, data.archive)
    except management.CategoryNotFound as exc:
        raise _missing(exc)
    except category_service.CategoryTransferError as exc:
        raise _bad(exc)
    except category_service.CategoryInUseError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


@router.get("/api/tags")
async def list_tags(
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> list[dict[str, Any]]:
    return await tag_migration.list_tags(session, ctx.workspace.id)


@router.get("/api/tags/migrate-imported/preview")
async def migrate_preview(
    ctx: WorkspaceContext = Depends(current_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> dict[str, Any]:
    return await tag_migration.preview(session, ctx.workspace.id)


@router.post("/api/tags/migrate-imported")
async def migrate_apply(
    data: MigrateTagsRequest,
    ctx: WorkspaceContext = Depends(current_writable_workspace),
    session: AsyncSession = Depends(get_async_session),
) -> dict[str, Any]:
    try:
        return await tag_migration.apply(session, ctx.workspace.id, data.transaction_ids)
    except tag_migration.TagMigrationRefused as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": exc.code, "message": str(exc)})
