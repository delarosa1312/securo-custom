"""A synthetic Pluggy bank for #39. No live provider, no credentials, no network.

Upstream's real `PluggyProvider` parses hand-written Pluggy JSON served by an `httpx.MockTransport`, and upstream's
real `sync_connection` stores the rows. Any URL the fake bank does not know fails the test, so nothing can reach a
real service. Everything here is synthetic.
"""
from __future__ import annotations

import uuid
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional
from unittest.mock import AsyncMock, patch

import httpx

from app.models.account import Account
from app.models.bank_connection import BankConnection
from app.providers.pluggy import PluggyProvider
from app.services.connection_service import sync_connection

ITEM_ID = "synthetic-item"
_REAL_CLIENT = httpx.AsyncClient


@dataclass
class FakePluggy:
    """What the bank reports: accounts by Pluggy id, and each account's transactions."""

    accounts: dict[str, dict] = field(default_factory=dict)
    transactions: dict[str, list[dict]] = field(default_factory=dict)
    requests: list[str] = field(default_factory=list)

    def account(self, pluggy_id: str, name: str, kind: str, balance: str, subtype: Optional[str] = None, **credit):
        self.accounts[pluggy_id] = {
            "id": pluggy_id, "name": name, "type": kind, "subtype": subtype, "balance": float(balance),
            "currencyCode": "BRL", "itemId": ITEM_ID, **({"creditData": credit} if credit else {}),
        }
        self.transactions.setdefault(pluggy_id, [])

    def row(self, pluggy_id: str, tx_id: str, when: str, amount: str, description: str, *, pending=False,
            kind: Optional[str] = None, **card_meta) -> dict:
        value = Decimal(amount)
        payload = {
            "id": tx_id, "accountId": pluggy_id, "date": f"{when}T12:00:00.000Z", "description": description,
            "amount": float(value), "currencyCode": "BRL", "type": kind or ("DEBIT" if value < 0 else "CREDIT"),
            "status": "PENDING" if pending else "POSTED",
        }
        if card_meta:
            payload["creditCardMetadata"] = card_meta
        rows = self.transactions[pluggy_id]
        rows[:] = [r for r in rows if r["id"] != tx_id] + [payload]
        return payload

    def drop(self, pluggy_id: str, tx_id: str) -> None:
        self.transactions[pluggy_id] = [r for r in self.transactions[pluggy_id] if r["id"] != tx_id]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path, params = request.url.path, request.url.params
        self.requests.append(f"{request.method} {path}")
        if request.url.host != "api.pluggy.ai":
            raise AssertionError(f"the fake bank refuses {request.url}")
        if request.method == "GET" and path == "/accounts":
            return httpx.Response(200, json={"results": list(self.accounts.values())})
        if request.method == "GET" and path == "/v2/transactions":
            rows = self.transactions.get(params.get("accountId", ""), [])
            if "dateFrom" in params:
                rows = [r for r in rows if r["date"][:10] >= params["dateFrom"][:10]]
            return httpx.Response(200, json={"results": [] if "after" in params else rows, "next": None})
        if request.method == "GET" and path in ("/bills", "/investments"):
            return httpx.Response(200, json={"results": [], "totalPages": 1})
        if request.method == "GET" and path == f"/items/{ITEM_ID}":
            return httpx.Response(200, json={"id": ITEM_ID, "status": "UPDATED", "connector": {"name": "Synthetic Bank"}})
        raise AssertionError(f"the fake bank does not serve {request.method} {request.url}")

    def client(self, *args, **kwargs) -> httpx.AsyncClient:
        return _REAL_CLIENT(transport=httpx.MockTransport(self._handle), timeout=kwargs.get("timeout"))


async def connect(session, user, workspace, bank: FakePluggy) -> tuple[BankConnection, dict[str, Account]]:
    """A connection with one local account per bank account, as the first import leaves them."""
    connection = BankConnection(
        id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, provider="pluggy", external_id=ITEM_ID,
        institution_name="Synthetic Bank", credentials={"item_id": ITEM_ID}, status="active", settings={},
        logo_url="https://example.invalid/logo.png", created_at=datetime.now(timezone.utc),
    )
    session.add(connection)
    await session.flush()
    accounts = {}
    for pluggy_id, payload in bank.accounts.items():
        kind = PluggyProvider._map_account_type(payload["type"], payload.get("subtype"))
        accounts[pluggy_id] = Account(
            id=uuid.uuid4(), user_id=user.id, workspace_id=workspace.id, connection_id=connection.id,
            external_id=pluggy_id, name=payload["name"], type=kind, balance=Decimal("0"), currency="BRL",
        )
        session.add(accounts[pluggy_id])
    await session.commit()
    return connection, accounts


async def sync(session, connection: BankConnection, workspace, user, bank: FakePluggy) -> None:
    """One sync through the real provider parser and the real sync, against the fake bank only."""
    with ExitStack() as stack:
        stack.enter_context(patch("app.providers.pluggy.httpx.AsyncClient", side_effect=bank.client))
        stack.enter_context(patch.object(PluggyProvider, "_ensure_api_key", new=AsyncMock(return_value="synthetic")))
        stack.enter_context(patch("app.services.connection_service.get_provider", return_value=PluggyProvider()))
        await sync_connection(session, connection.id, workspace.id, user.id)
