"""#28 and backups: a recognized series is backed up, and a backup restored as a new workspace keeps it beside the
original (review H1: the record's key is unique per workspace, not per series id). Synthetic data."""

import pytest
from sqlalchemy import select

from app.fork import installment_recognition as recognition
from app.fork.models import RecognizedInstallmentSeries
from app.services import backup_service
from tests.fork._delete_data import card
from tests.fork.test_installment_recognition import store_run


@pytest.fixture
def backup_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(backup_service, "BACKUP_STORAGE_PATH", tmp_path)
    yield tmp_path


@pytest.mark.asyncio
async def test_a_backup_restored_as_a_new_workspace_keeps_the_recognized_series(
    client, auth_headers, backup_dir, session, test_user, test_workspace
):
    acc = await card(session, test_user, test_workspace)
    rows = await store_run(session, test_user, test_workspace, acc)
    ws_id = test_workspace.id
    done = await recognition.apply(session, ws_id, [row.id for row in rows])

    run = await client.post("/api/backups/run", json={"content": "both"}, headers=auth_headers)
    assert run.status_code in (200, 201), run.text
    restored = await client.post(
        f"/api/backups/{run.json()['id']}/restore",
        json={"content": "both", "mode": "new_workspace"},
        headers=auth_headers,
    )
    assert restored.status_code in (200, 201), restored.text

    session.expire_all()
    records = (await session.execute(select(RecognizedInstallmentSeries))).scalars().all()
    by_workspace = {record.workspace_id: str(record.series_id) for record in records}
    assert len(by_workspace) == 2 and set(by_workspace.values()) == {done["series_id"]}
    (new_ws,) = set(by_workspace) - {ws_id}
    found = await recognition.preview(session, new_ws)
    assert [(s["numbers"], s["total_installments"]) for s in found["recognized"]] == [([3, 4, 5], 10)]
