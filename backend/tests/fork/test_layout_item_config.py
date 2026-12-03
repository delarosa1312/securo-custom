"""Fork #120: a dashboard layout item may carry a small `config` (a widget's saved mode)."""
import pytest
from httpx import AsyncClient

from app.models.workspace import Workspace

pytestmark = pytest.mark.asyncio

URL = "/api/ui/layouts/dashboard"


def _in(workspace: Workspace, headers: dict) -> dict:
    return {**headers, "X-Workspace-Id": str(workspace.id)}


async def test_config_round_trips_and_old_items_read_as_before(client: AsyncClient, auth_headers, test_workspace):
    headers = _in(test_workspace, auth_headers)
    items = [
        {"id": "fork-results", "span": 6, "config": {"view": "chart"}},
        {"id": "fork-categories", "config": {"side": "expenses", "form": "donut", "budget": True}},
        {"id": "overview"},
    ]
    saved = await client.put(URL, json={"items": items}, headers=headers)
    assert saved.status_code == 200
    assert saved.json() == items
    layouts = (await client.get("/api/ui/layouts", headers=headers)).json()
    assert layouts["dashboard"] == items


async def test_empty_config_is_left_out(client: AsyncClient, auth_headers, test_workspace):
    headers = _in(test_workspace, auth_headers)
    saved = await client.put(URL, json={"items": [{"id": "overview", "config": {}}]}, headers=headers)
    assert saved.json() == [{"id": "overview"}]


@pytest.mark.parametrize(
    "config",
    [
        {"Bad-Key": "x"},
        {"k": "x" * 41},
        {f"k{i}": 1 for i in range(9)},
        {"nested": {"a": 1}},
    ],
)
async def test_bad_config_is_refused(client: AsyncClient, auth_headers, test_workspace, config):
    headers = _in(test_workspace, auth_headers)
    response = await client.put(URL, json={"items": [{"id": "overview", "config": config}]}, headers=headers)
    assert response.status_code == 422
