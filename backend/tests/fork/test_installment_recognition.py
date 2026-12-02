"""#28: recognize installment purchases among imported rows. The preview lists runs of parcel markers and writes
nothing; applying one run sets the installment fields and a series id on exactly those rows; a recognized series
keeps the count and total the export named; undo clears it. REST and MCP answer alike. Synthetic data only."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import func, select

import mcp_server.tools  # noqa: F401
from app.fork import installment_lifecycle
from app.fork import installment_markers as markers
from app.fork import installment_recognition as recognition
from app.fork.models import RecognizedInstallmentSeries
from app.models.transaction import Transaction
from app.schemas.transaction import TransactionUpdate
from app.services import transaction_service
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._delete_data import card, ids, purchase
from tests.fork._lifecycle_data import other_workspace

STORE = "Synthetic Store"


def _month(start: date, months: int, day: int | None = None) -> date:
    month = start.month - 1 + months
    return date(start.year + month // 12, month % 12 + 1, day or start.day)


async def imported(session, user, ws, acc, description, amount="45.00", on=date(2025, 3, 8), *, notes=None,
                   source="ofx", type_="debit", currency="BRL", **extra) -> Transaction:
    row = Transaction(
        id=uuid.uuid4(), user_id=user.id, workspace_id=ws.id, account_id=acc.id, description=description,
        amount=Decimal(amount), amount_primary=Decimal(amount), currency=currency, date=on, type=type_,
        source=source, status="posted", notes=notes, **extra,
    )
    session.add(row)
    await session.flush()
    return row


async def store_run(session, user, ws, acc, numbers=(3, 4, 5), count=10, *, text=STORE, amount="45.00", day=8):
    """The issue's example: "Synthetic Store PARC 03/10" for 45.00 on three statements in a row."""
    start = date(2025, 3, day)
    rows = [
        await imported(session, user, ws, acc, f"{text} PARC {n:02d}/{count}", amount, _month(start, i))
        for i, n in enumerate(numbers)
    ]
    await session.commit()
    return rows


async def everything(session, ws) -> list[tuple]:
    """Every row of the workspace with the fields recognition could touch. A refusal rolls back and expires the
    ORM objects, so the refusal tests pass ids taken before it."""
    ws_id = ws if isinstance(ws, uuid.UUID) else ws.id
    found = await session.execute(
        select(
            Transaction.id, Transaction.description, Transaction.amount, Transaction.date, Transaction.status,
            Transaction.notes, Transaction.installment_number, Transaction.total_installments,
            Transaction.installment_total_amount, Transaction.installment_series_id,
        ).where(Transaction.workspace_id == ws_id).order_by(Transaction.id)
        .execution_options(populate_existing=True)
    )
    return [tuple(row) for row in found.all()]


@pytest_asyncio.fixture
async def ext(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


def _marker(description: str, notes: str | None) -> markers.Marker:
    found = markers.find(description, notes)
    assert found is not None, description
    return found


def test_markers():
    found = _marker("Synthetic Store PARC 03/10", None)
    assert (found.number, found.count, found.where, found.base) == (3, 10, "description", "synthetic store")
    assert _marker("SYNTHETIC STORE PARC03/10", None).base == "synthetic store"
    assert (_marker("Synthetic Shop Parcela 2 de 6", None).number, _marker("Synthetic Shop Parcela 2/6", None).count) == (2, 6)
    note = _marker("Synthetic Gym", "Imported\nParcela (Synthetic App): 3/10\n")
    assert (note.number, note.count, note.where, note.base) == (3, 10, "note", "synthetic gym")
    for text in ("Synthetic Bike 4/12", "Synthetic Bike (4/12)", "Synthetic Condo Fee 01/26", "Synthetic Fee REF 10/25",
                 "Synthetic Store PARC 11/10", "Synthetic Store PARC 1/1", "Synthetic Store PARC 3/73",
                 "Synthetic Payment 03/10/2025", "4/12", "Synthetic Lunch", "Synthetic parcelamento 3/10x"):
        assert markers.find(text, None) is None, text


@pytest.mark.asyncio
async def test_the_issue_example_is_one_candidate_and_the_preview_writes_nothing(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await store_run(session, test_user, test_workspace, acc)
    before = await everything(session, test_workspace)

    found = await recognition.preview(session, test_workspace.id)
    assert len(found["candidates"]) == 1
    one = found["candidates"][0]
    assert [p["installment_number"] for p in one["parcels"]] == [3, 4, 5]
    assert (one["total_installments"], one["recorded_count"], one["recorded_amount"]) == (10, 3, Decimal("135.00"))
    assert (one["missing_before_last"], one["remaining_count"], one["remaining_amount"]) == ([1, 2], 5, Decimal("225.00"))
    assert (one["estimated_total"], one["total_is_estimate"]) == (Decimal("450.00"), True)
    assert one["last_expected"] == "2025-10-08" and one["refusal"] is None
    assert one["apply_body"] == {"transaction_ids": ids(rows)}
    assert found["recognized"] == []
    assert await everything(session, test_workspace) == before


@pytest.mark.asyncio
async def test_never_proposed(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    await purchase(session, test_user, test_workspace, acc, description="Synthetic Series PARC 01/04")
    synced = [await imported(session, test_user, test_workspace, acc, f"Synthetic Bank PARC 0{n}/06", on=_month(date(2025, 1, 5), n), source="sync") for n in (1, 2)]
    for n in (1, 2):
        await imported(session, test_user, test_workspace, acc, f"Synthetic Numbered PARC 0{n}/06", on=_month(date(2025, 1, 5), n), installment_number=n, total_installments=6)
    await imported(session, test_user, test_workspace, acc, "Synthetic Lunch", on=date(2025, 2, 1))
    await imported(session, test_user, test_workspace, acc, "Synthetic Transfer PARC 01/02", transfer_pair_id=uuid.uuid4())
    # A bare "n/N" is never read (a date, a size or a reference month).
    await imported(session, test_user, test_workspace, acc, "Synthetic Size 3/10")
    await imported(session, test_user, test_workspace, acc, "Synthetic Ride 03/10", on=date(2025, 4, 3))
    await imported(session, test_user, test_workspace, acc, "Synthetic Ride 04/10", on=date(2025, 4, 4))
    # Reference months a month apart are not parcels (review M1).
    for m in (1, 2, 3):
        await imported(session, test_user, test_workspace, acc, f"Synthetic Condo Fee 0{m}/26", "500.00", date(2026, m, 5))
    await session.commit()

    assert synced and (await recognition.preview(session, test_workspace.id))["candidates"] == []


@pytest.mark.asyncio
async def test_runs_split_by_amount_cadence_and_marker_kind(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    small = await store_run(session, test_user, test_workspace, acc, (1, 2))
    big = await store_run(session, test_user, test_workspace, acc, (1, 2), amount="300.00")
    # A gap of one month in the export keeps the run; the note line counts as a marker.
    gym = [
        await imported(session, test_user, test_workspace, acc, "Synthetic Gym", "60.00", _month(date(2025, 1, 2), m),
                       notes=f"Parcela (Synthetic App): {n}/6")
        for m, n in ((0, 1), (2, 3))
    ]
    await session.commit()

    found = await recognition.preview(session, test_workspace.id)
    runs = sorted(c["apply_body"]["transaction_ids"] for c in found["candidates"])
    assert runs == sorted([ids(small), ids(big), ids(gym)])
    gym_candidate = next(c for c in found["candidates"] if c["description"] == "Synthetic Gym")
    assert (gym_candidate["missing_before_last"], gym_candidate["estimated_total"]) == ([2], Decimal("360.00"))


@pytest.mark.asyncio
async def test_apply_sets_the_fields_on_those_rows_only(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await store_run(session, test_user, test_workspace, acc)
    other = await store_run(session, test_user, test_workspace, acc, (1, 2), 6, text="Synthetic Shop")
    before = {row[0]: row for row in await everything(session, test_workspace)}
    ws_id, row_ids, other_ids = test_workspace.id, [row.id for row in rows], ids(other)

    done = await recognition.apply(session, ws_id, row_ids)
    assert done["applied"] is True and done["estimated_total"] == Decimal("450.00")
    after = {row[0]: row for row in await everything(session, test_workspace)}
    series = {after[row.id][9] for row in rows}
    assert len(series) == 1 and None not in series
    for row, n in zip(rows, (3, 4, 5)):
        assert after[row.id][:6] == before[row.id][:6]  # description, amount, date, status and notes never change
        assert after[row.id][6:9] == (n, 10, Decimal("450.00"))
    assert all(after[key] == before[key] for key in before if key not in {row.id for row in rows})

    found = await recognition.preview(session, ws_id)
    assert [c["apply_body"]["transaction_ids"] for c in found["candidates"]] == [other_ids]
    assert [(s["series_id"], s["numbers"], s["total_installments"]) for s in found["recognized"]] == [(done["series_id"], [3, 4, 5], 10)]

    with pytest.raises(recognition.RecognitionRefused, match="changed since the preview"):
        await recognition.apply(session, ws_id, row_ids)
    with pytest.raises(recognition.RecognitionRefused, match="changed since the preview"):
        await recognition.apply(session, ws_id, [uuid.UUID(other_ids[0])])
    # The total the user saw must still be the total (review: apply re-checks the figures, not only the ids).
    with pytest.raises(recognition.RecognitionRefused, match="changed since the preview"):
        await recognition.apply(session, ws_id, [uuid.UUID(value) for value in other_ids], Decimal("1.00"))
    assert await session.scalar(select(func.count()).select_from(RecognizedInstallmentSeries)) == 1


@pytest.mark.asyncio
async def test_a_run_that_repeats_a_parcel_in_securo_is_shown_and_refused(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    series = await purchase(session, test_user, test_workspace, acc, (("45.00", "posted"),) * 4, description="Synthetic Store", start=date(2025, 3, 6))
    rows = [await imported(session, test_user, test_workspace, acc, f"{STORE} PARC 0{n}/04", on=_month(date(2025, 3, 8), n - 1)) for n in (2, 3)]
    await session.commit()
    before = await everything(session, test_workspace)

    one = (await recognition.preview(session, test_workspace.id))["candidates"][0]
    assert one["refusal"] == recognition.DUPLICATE
    assert [(d["installment_number"], d["existing_id"]) for d in one["duplicates"]] == [(2, str(series[1].id)), (3, str(series[2].id))]
    ws_id, row_ids = test_workspace.id, [row.id for row in rows]
    with pytest.raises(recognition.RecognitionRefused, match="count it twice"):
        await recognition.apply(session, ws_id, row_ids)
    assert await everything(session, ws_id) == before


@pytest.mark.asyncio
async def test_a_recognized_series_keeps_its_count_and_total(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await store_run(session, test_user, test_workspace, acc)
    done = await recognition.apply(session, test_workspace.id, [row.id for row in rows])
    series_id = uuid.UUID(done["series_id"])

    # An amount edit with "All installments" reaches every recognized parcel (review H2) and leaves the count and total
    # the export named; so does the resync after a delete.
    ws_id, row_ids = test_workspace.id, [row.id for row in rows]
    await transaction_service.update_transaction(
        session, row_ids[0], ws_id, test_user.id, TransactionUpdate(amount=Decimal("40.00"), apply_to="all"),
    )
    amounts = (await session.execute(
        select(Transaction.amount).where(Transaction.id.in_(row_ids)).execution_options(populate_existing=True)
    )).scalars().all()
    assert sorted(amounts) == [Decimal("40.00")] * 3
    await transaction_service.bulk_delete_transactions(session, ws_id, [row_ids[2]])
    left = (await session.execute(
        select(Transaction).where(Transaction.installment_series_id == series_id).order_by(Transaction.installment_number)
        .execution_options(populate_existing=True)
    )).scalars().all()
    assert [(r.installment_number, r.total_installments, r.installment_total_amount) for r in left] == [
        (3, 10, Decimal("450.00")), (4, 10, Decimal("450.00")),
    ]
    assert await installment_lifecycle.series_to_resync(session, ws_id, [row_ids[0]]) == set()
    # A scope delete follows #44 on recognized parcels: posted ones stay (review H2).
    try:
        await transaction_service.delete_transaction(session, row_ids[0], ws_id, apply_to="all")
    except ValueError:
        await session.rollback()
    left_ids = (await session.execute(select(Transaction.id).where(Transaction.installment_series_id == series_id))).scalars().all()
    assert sorted(left_ids) == sorted(row_ids[:2])


@pytest.mark.asyncio
async def test_undo_clears_what_apply_set(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await store_run(session, test_user, test_workspace, acc)
    before = await everything(session, test_workspace)
    done = await recognition.apply(session, test_workspace.id, [row.id for row in rows])

    undone = await recognition.undo(session, test_workspace.id, uuid.UUID(done["series_id"]))
    assert undone["transaction_ids"] == sorted(ids(rows))
    assert await everything(session, test_workspace) == before
    # The record stays as the trace of the undo (#86) and no longer counts as recognized.
    records = (await session.execute(select(RecognizedInstallmentSeries))).scalars().all()
    assert [(str(r.series_id), r.undone_at is not None) for r in records] == [(done["series_id"], True)]
    assert not await recognition.keeps_own_figures(session, test_workspace.id, uuid.UUID(done["series_id"]))
    assert [c["apply_body"]["transaction_ids"] for c in (await recognition.preview(session, test_workspace.id))["candidates"]] == [ids(rows)]
    with pytest.raises(recognition.RecognitionRefused, match="Not a series recognized here"):
        await recognition.undo(session, test_workspace.id, uuid.UUID(done["series_id"]))


@pytest.mark.asyncio
async def test_another_workspace_sees_and_touches_nothing(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await store_run(session, test_user, test_workspace, acc)
    other = await other_workspace(session, test_user)
    await session.commit()

    ws_id, other_id, row_ids = test_workspace.id, other.id, [row.id for row in rows]
    assert (await recognition.preview(session, other_id))["candidates"] == []
    with pytest.raises(ValueError):
        await recognition.apply(session, other_id, row_ids)
    done = await recognition.apply(session, ws_id, row_ids)
    with pytest.raises(recognition.RecognitionRefused, match="Not a series recognized here"):
        await recognition.undo(session, other_id, uuid.UUID(done["series_id"]))


@pytest.mark.asyncio
async def test_rest_and_mcp_preview_apply_and_undo_alike(client, auth_headers, viewer_auth_headers, session, test_user, test_workspace, ext):
    acc = await card(session, test_user, test_workspace)
    rows = await store_run(session, test_user, test_workspace, acc)
    shop = await store_run(session, test_user, test_workspace, acc, (1, 2), 6, text="Synthetic Shop")
    tool = REGISTRY["propose_recognize_installments"].handler

    rest = await client.get("/api/installments/recognition", headers=viewer_auth_headers)
    assert rest.status_code == 200, rest.text
    body = rest.json()
    mcp = await tool(session=session, ctx=CallContext(user_id=test_user.id, conversation_id=uuid.uuid4()))
    assert [c["apply_body"] for c in mcp["candidates"]] == [c["apply_body"] for c in body["candidates"]]
    assert [c["estimated_total"] for c in mcp["candidates"]] == [float(c["estimated_total"]) for c in body["candidates"]]
    store = next(c for c in body["candidates"] if c["description"].startswith(STORE))

    viewer = await client.post("/api/installments/recognition/apply", headers=viewer_auth_headers, json=store["apply_body"])
    assert viewer.status_code == 403
    applied = await client.post("/api/installments/recognition/apply", headers=auth_headers, json=store["apply_body"])
    assert applied.status_code == 200, applied.text
    assert applied.json()["applied"] is True and applied.json()["estimated_total"] == "450.00"
    again = await client.post("/api/installments/recognition/apply", headers=auth_headers, json=store["apply_body"])
    assert again.status_code == 409 and again.json()["detail"]["code"] == "changed"

    # MCP: a preview of one candidate writes nothing; an internal caller cannot apply; an external one can.
    shop_ids = {"transaction_ids": ids(shop)}
    preview = await tool(session=session, ctx=ext, **shop_ids)
    assert preview["candidate"]["apply_body"] == shop_ids and "applied" not in preview
    internal = await tool(session=session, ctx=CallContext(user_id=test_user.id, conversation_id=uuid.uuid4()), apply=True, **shop_ids)
    assert "applied" not in internal
    assert (await tool(session=session, ctx=ext, transaction_ids=[str(uuid.uuid4())]))["error"] == recognition.CHANGED
    stale = await tool(session=session, ctx=ext, apply=True, estimated_total=1.0, **shop_ids)
    assert stale["error_code"] == "changed"
    mcp_applied = await tool(session=session, ctx=ext, apply=True, estimated_total=270.0, **shop_ids)
    assert mcp_applied["applied"] is True and mcp_applied["estimated_total"] == 45.0 * 6

    series_id = applied.json()["series_id"]
    unknown = await client.post(f"/api/installments/recognition/{uuid.uuid4()}/undo", headers=auth_headers)
    assert unknown.status_code == 404 and unknown.json()["detail"]["code"] == "not_recognized"
    undone = await client.post(f"/api/installments/recognition/{series_id}/undo", headers=auth_headers)
    assert undone.status_code == 200 and sorted(undone.json()["transaction_ids"]) == sorted(ids(rows))
    undo_mcp = await tool(session=session, ctx=ext, undo_series_id=mcp_applied["series_id"], apply=True)
    assert undo_mcp["undone"] is True


@pytest.mark.asyncio
async def test_the_next_statement_joins_the_recognized_purchase(session, test_user, test_workspace):
    """Review H3: importing "PARC 06/10" after 3 to 5 were applied adds it to that series, never a second one; a
    parcel the series already holds, close in date, is refused (#86: a month or more apart it is another purchase)."""
    acc = await card(session, test_user, test_workspace)
    rows = await store_run(session, test_user, test_workspace, acc)
    ws_id = test_workspace.id
    done = await recognition.apply(session, ws_id, [row.id for row in rows])
    sixth = await imported(session, test_user, test_workspace, acc, f"{STORE} PARC 06/10", on=date(2025, 6, 9))
    again = await imported(session, test_user, test_workspace, acc, f"{STORE} PARC 05/10", on=date(2025, 4, 20))
    await session.commit()
    sixth_id, again_id = sixth.id, again.id

    found = {tuple(c["apply_body"]["transaction_ids"]): c for c in (await recognition.preview(session, ws_id))["candidates"]}
    nxt = found[(str(sixth_id),)]
    assert (nxt["extends_series_id"], nxt["extends_numbers"], nxt["recorded_numbers"]) == (done["series_id"], [3, 4, 5], [3, 4, 5, 6])
    assert (nxt["remaining_count"], nxt["remaining_amount"], nxt["estimated_total"]) == (4, Decimal("180.00"), Decimal("450.00"))
    repeat = found[(str(again_id),)]
    assert repeat["refusal"] == recognition.DUPLICATE and repeat["extends_series_id"] is None
    assert [(d["installment_number"], d["existing_id"]) for d in repeat["duplicates"]] == [(5, str(rows[2].id))]

    joined = await recognition.apply(session, ws_id, [sixth_id], Decimal("450.00"))
    assert joined["series_id"] == done["series_id"]
    state = (await session.execute(
        select(Transaction.installment_number, Transaction.total_installments, Transaction.installment_total_amount)
        .where(Transaction.installment_series_id == uuid.UUID(done["series_id"]))
        .order_by(Transaction.installment_number).execution_options(populate_existing=True)
    )).all()
    assert [tuple(r) for r in state] == [(n, 10, Decimal("450.00")) for n in (3, 4, 5, 6)]
    assert await session.scalar(select(func.count()).select_from(RecognizedInstallmentSeries)) == 1
    with pytest.raises(recognition.RecognitionRefused, match="count it twice"):
        await recognition.apply(session, ws_id, [again_id])


@pytest.mark.asyncio
async def test_one_file_imported_twice_is_flagged_and_applied_once(session, test_user, test_workspace):
    """Review M2/M3: twin runs are marked; after one is applied the other repeats its parcels and is refused."""
    acc = await card(session, test_user, test_workspace)
    await store_run(session, test_user, test_workspace, acc)
    await store_run(session, test_user, test_workspace, acc)
    ws_id = test_workspace.id

    found = (await recognition.preview(session, ws_id))["candidates"]
    assert len(found) == 2 and all(c["twin"] for c in found)
    # Which row of a twin pair lands in which run is arbitrary; the preview's ids are what the user applies.
    first_ids, second_ids = ([uuid.UUID(v) for v in c["apply_body"]["transaction_ids"]] for c in found)
    await recognition.apply(session, ws_id, first_ids)
    left = (await recognition.preview(session, ws_id))["candidates"]
    assert [c["refusal"] for c in left] == [recognition.DUPLICATE]
    with pytest.raises(recognition.RecognitionRefused) as refused:
        await recognition.apply(session, ws_id, second_ids)
    assert refused.value.code == "duplicate"


@pytest.mark.asyncio
async def test_a_series_id_is_recognized_per_workspace(session, test_user, test_workspace):
    """Review H1: a backup restored as a new workspace keeps its series ids, so the record is unique per workspace and
    the resync hooks read only their own workspace."""
    other = await other_workspace(session, test_user)
    series_id = uuid.uuid4()
    session.add_all([
        RecognizedInstallmentSeries(workspace_id=test_workspace.id, series_id=series_id),
        RecognizedInstallmentSeries(workspace_id=other.id, series_id=series_id),
    ])
    await session.commit()
    third = await other_workspace(session, test_user)
    await session.commit()
    assert await recognition.keeps_own_figures(session, other.id, series_id)
    assert not await recognition.keeps_own_figures(session, third.id, series_id)
    assert await recognition.recognized_among(session, third.id, {series_id}) == set()
