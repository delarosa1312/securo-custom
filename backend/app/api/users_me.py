"""The owner's own profile update, with the account's row taken first (#567).

fastapi-users builds `PATCH /api/users/me` from the account its authenticator
loaded, and writes it afterwards. An administrator deleting that account at the
same moment commits in between, so the write matched no row: SQLAlchemy raised
``StaleDataError`` and the profile edit answered 500 in two rounds of twelve.
Taking the row with a lock before anything is written makes the two queue, the
way the administrative routes already do: if the deletion went first this
answers 404 instead of failing.

Only this route replaces the library's; `GET /api/users/me` stays the one
fastapi-users mounts (see `app/main.py`).
"""

from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from fastapi_users import exceptions
from fastapi_users.router.common import ErrorCode
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import (
    SESSION_TOKEN_HEADER,
    UserManager,
    fastapi_users,
    get_jwt_strategy,
    password_stamp,
    stamp_of,
)
from app.core.database import get_async_session
from app.fork.workspace_currency import bound_to_currency_workspace, overlay_preferences
from app.models.user import User
from app.schemas.user import UserRead, UserUpdate

GONE = "This account no longer exists"

router = APIRouter(prefix="/api/users/me", tags=["users"])


async def _request_workspace_id(
    x_workspace_id: Optional[str], user: User, session: AsyncSession, *, strict: bool = True
):
    """The workspace this profile request addresses (fork #151), or None.

    Membership is checked like on every workspace route; a person with no
    workspace left, or one the header names wrongly, simply gets upstream's
    single currency rather than an error on their own profile.
    """
    from app.core.workspace_context import resolve_workspace

    try:
        return (await resolve_workspace(x_workspace_id, user, session)).id
    except HTTPException:
        if x_workspace_id and strict:
            raise
        if x_workspace_id:
            # A stale id (archived, left): read the default workspace, the one the
            # client falls back to, instead of showing no workspace's currency.
            return await _request_workspace_id(None, user, session, strict=False)
        return None

# The same dependency the library's route used: a session JWT, and nothing an
# access token can reach (an unlisted route, ADR 0012).
current_user = fastapi_users.current_user(active=True)


# Hidden from the schema: the library route of the same name stays the documented one.
@router.get("", response_model=UserRead, include_in_schema=False)
async def read_me(
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_async_session),
    x_workspace_id: Optional[str] = Header(default=None, alias="X-Workspace-Id"),
):
    """The caller's account, with the currency of the workspace being viewed (fork #151)."""
    workspace_id = await _request_workspace_id(x_workspace_id, user, session, strict=False)
    item = UserRead.model_validate(user)
    item.preferences = overlay_preferences(item.preferences, workspace_id)
    return item


@router.patch(
    "",
    response_model=UserRead,
    name="users:patch_current_user",
    responses={status.HTTP_401_UNAUTHORIZED: {"description": "Missing token or inactive user."}},
)
async def update_me(
    request: Request,
    response: Response,
    user_update: UserUpdate,
    user: User = Depends(current_user),
    session: AsyncSession = Depends(get_async_session),
    user_manager: UserManager = Depends(fastapi_users.get_user_manager),
    x_workspace_id: Optional[str] = Header(default=None, alias="X-Workspace-Id"),
):
    """Change the caller's own account, once its row is taken for writing."""
    # The stamp this session's token was checked against when the account was
    # loaded. Read it before the lock: the lock reloads this same object.
    session_stamp = password_stamp(user)
    locked = (
        await session.execute(
            select(User)
            .where(User.id == user.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if locked is None:
        # The deletion went first, so this account is no longer there.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=GONE)
    if password_stamp(locked) != session_stamp:
        # A reset or another change committed after this session was checked
        # and before the row was taken: the session ended with it (ADR 0063).
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")

    # Only a preferences change depends on the workspace: a password or theme
    # change must not fail because the header names one the caller lost.
    workspace_id = await _request_workspace_id(
        x_workspace_id, user, session, strict="preferences" in user_update.model_fields_set
    )
    try:
        with bound_to_currency_workspace(workspace_id):
            updated = await user_manager.update(
                user_update, locked, safe=True, request=request
            )
    except exceptions.InvalidPasswordException as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": ErrorCode.UPDATE_USER_INVALID_PASSWORD,
                "reason": exc.reason,
            },
        ) from exc
    except exceptions.UserAlreadyExists as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=ErrorCode.UPDATE_USER_EMAIL_ALREADY_EXISTS,
        ) from exc
    if user_update.password is not None:
        # The new password ended every session issued before it, this one
        # included (ADR 0063). The person who changed it stays signed in, under
        # the stamp this request wrote: the row read back after the commit may
        # already carry a later reset's, and that one must end this session.
        response.headers[SESSION_TOKEN_HEADER] = get_jwt_strategy().write_token_under(
            updated, stamp_of(user_manager.written_password_set_at)
        )
    item = UserRead.model_validate(updated)
    item.preferences = overlay_preferences(item.preferences, workspace_id)
    return item
