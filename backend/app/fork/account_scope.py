"""Fork #96: which accounts each view shows, kept with the person's layouts.

Stored as one more surface of `ui_layouts` (no migration): its items are
`{"id": <view id>, "scope": {...}}`. The selection is a view preference only:
it never changes the available-balance setting, a Collection or any record.
"""

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

#: The surface that holds each view's account selection, beside dashboard and reports.
ACCOUNT_SCOPES_SURFACE = "account_scopes"
AccountScopesSurface = Literal["account_scopes"]

#: More accounts than anyone keeps open; bounds what one save can carry.
MAX_SCOPE_ACCOUNTS = 500


class AccountScope(BaseModel):
    """`all` and `available` follow the accounts as they change; `custom` is the ticked list ([] is none)."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["all", "available", "custom"]
    account_ids: list[uuid.UUID] | None = Field(default=None, max_length=MAX_SCOPE_ACCOUNTS)

    @model_validator(mode="after")
    def _ids_only_for_custom(self) -> "AccountScope":
        if self.mode == "custom":
            if self.account_ids is None:
                raise ValueError("a custom selection lists its accounts")
            self.account_ids = list(dict.fromkeys(self.account_ids))
        elif self.account_ids is not None:
            raise ValueError("only a custom selection lists accounts")
        return self

    @model_serializer(mode="wrap")
    def _plain(self, handler):
        # Stored in a JSON column: ids as strings, no empty key for the live modes.
        data = handler(self)
        if self.account_ids is None:
            data.pop("account_ids", None)
        else:
            data["account_ids"] = [str(account_id) for account_id in self.account_ids]
        return data
