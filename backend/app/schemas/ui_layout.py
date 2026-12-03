import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer

from app.fork.account_scope import AccountScope, AccountScopesSurface

#: The surfaces someone can arrange from the library.
Surface = Literal["dashboard", "reports"] | AccountScopesSurface

#: A library item: a built-in id (`balance-flow`) or, later, a plugin's
#: (`plugin:owner/name:key`). The frontend owns the registry.
ITEM_ID_PATTERN = r"^[a-z0-9][a-z0-9:/_.-]{0,159}$"
MAX_ITEMS = 40
CONFIG_KEY_PATTERN = r"^[a-z][a-zA-Z0-9_]{0,31}$"
MAX_CONFIG_KEYS = 8
MAX_CONFIG_VALUE = 40


#: Widths a dashboard widget can take, in columns of a 12-column grid:
#: a third, a half, two thirds, the whole row.
Span = Literal[4, 6, 8, 12]


class LayoutItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ITEM_ID_PATTERN)
    #: How wide the item is; none is the item's own default width.
    span: Span | None = None
    #: Fork #96: the accounts a view shows (surface `account_scopes` only).
    scope: AccountScope | None = None
    #: Fork #120: a widget's saved mode (for example `{"view": "chart"}`); the frontend owns the keys.
    config: dict[str, str | int | bool] | None = None

    @field_validator("config")
    @classmethod
    def _small_config(cls, config):
        if config is None:
            return None
        if len(config) > MAX_CONFIG_KEYS:
            raise ValueError("too many options")
        for key, value in config.items():
            if not re.fullmatch(CONFIG_KEY_PATTERN, key):
                raise ValueError("invalid option name")
            if isinstance(value, str) and len(value) > MAX_CONFIG_VALUE:
                raise ValueError("option value too long")
        return config

    @model_serializer(mode="wrap")
    def _without_default_span(self, handler):
        # An item at its default width reads back as just its id.
        data = handler(self)
        if data.get("span") is None:
            data.pop("span", None)
        if data.get("scope") is None:
            data.pop("scope", None)
        if not data.get("config"):
            data.pop("config", None)
        return data


class LayoutWrite(BaseModel):
    items: list[LayoutItem] = Field(max_length=MAX_ITEMS)

    @field_validator("items")
    @classmethod
    def _unique(cls, items: list[LayoutItem]) -> list[LayoutItem]:
        ids = [item.id for item in items]
        if len(ids) != len(set(ids)):
            raise ValueError("an item can appear only once")
        return items


class LayoutsRead(BaseModel):
    """Each surface as arranged, or null for Securo's default."""

    dashboard: list[LayoutItem] | None = None
    reports: list[LayoutItem] | None = None
    #: Fork #96: each view's account selection; left out when none is saved.
    account_scopes: list[LayoutItem] | None = None

    @model_serializer(mode="wrap")
    def _without_unsaved_scopes(self, handler):
        data = handler(self)
        if data.get("account_scopes") is None:
            data.pop("account_scopes", None)
        return data
