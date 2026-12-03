"""#86: installment recognition before its first release. A repeated purchase of the same store is its own series,
not a duplicate; refunds that name a parcel are never proposed; Undo keeps its trace; two candidates of one
purchase split by an irregular amount can be combined into one series (REST and MCP alike); and the export shapes
the review listed (complete, irregular, payoff lump, date variation, repeated number, foreign currency, note
markers). Synthetic data only."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

import mcp_server.tools  # noqa: F401
from app.fork import installment_markers as markers
from app.fork import installment_recognition as recognition
from app.fork.models import RecognizedInstallmentSeries
from app.models.transaction import Transaction
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._delete_data import card, ids
from tests.fork.test_installment_recognition import ext, everything, imported  # noqa: F401  (ext is a fixture)

STORE = "Synthetic Store"


async def _rows(session, user, ws, acc, plan, *, text=STORE, count=10, start=date(2025, 3, 8), **kw):
    """plan: (parcel number, amount, day offset from start)."""
    out = []
    for n, amount, offset in plan:
        on = date.fromordinal(start.toordinal() + offset)
        out.append(await imported(session, user, ws, acc, f"{text} PARC {n:02d}/{count}", amount, on, **kw))
    await session.commit()
    return out


def _by_ids(found):
    return {tuple(sorted(c["apply_body"]["transaction_ids"])): c for c in found["candidates"]}


def _key(rows):
    return tuple(sorted(ids(rows)))


async def _series_state(session, series_id):
    found = await session.execute(
        select(Transaction.installment_number, Transaction.total_installments, Transaction.installment_total_amount)
        .where(Transaction.installment_series_id == uuid.UUID(series_id))
        .order_by(Transaction.installment_number).execution_options(populate_existing=True)
    )
    return [tuple(r) for r in found.all()]


# A1: the same store, count and amount bought twice ------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("a_first", [True, False])
async def test_a_repeated_purchase_is_its_own_series_in_either_order(session, test_user, test_workspace, a_first):
    """A = 1..4 of 6 at 45.00 from 2025-03-08, B = 1..2 of 6 at 45.00 two months later. Neither is a twin; applied
    in either order they make two series of 6 parcels, 270.00 each."""
    acc = await card(session, test_user, test_workspace)
    a = await _rows(session, test_user, test_workspace, acc, [(n, "45.00", 30 * (n - 1)) for n in (1, 2, 3, 4)], count=6)
    b = await _rows(session, test_user, test_workspace, acc, [(n, "45.00", 61 + 30 * (n - 1)) for n in (1, 2)], count=6)
    ws_id, a_ids, b_ids = test_workspace.id, [r.id for r in a], [r.id for r in b]
    found = _by_ids(await recognition.preview(session, ws_id))
    assert set(found) == {_key(a), _key(b)}
    assert not any(c["twin"] or c["refusal"] for c in found.values())

    first, second = (a_ids, b_ids) if a_first else (b_ids, a_ids)
    one = await recognition.apply(session, ws_id, first)
    left = (await recognition.preview(session, ws_id))["candidates"]
    assert len(left) == 1 and left[0]["refusal"] is None and left[0]["extends_series_id"] is None
    two = await recognition.apply(session, ws_id, second)
    assert one["series_id"] != two["series_id"]
    by_series = {s["series_id"]: s for s in (await recognition.preview(session, ws_id))["recognized"]}
    assert sorted(len(s["numbers"]) for s in by_series.values()) == [2, 4]
    assert {(s["total_installments"], s["installment_total_amount"]) for s in by_series.values()} == {(6, Decimal("270.00"))}


@pytest.mark.asyncio
async def test_a_true_twin_is_still_refused_after_the_first_is_applied(session, test_user, test_workspace):
    """The same parcels a few days apart (one file imported twice, the dates shifted): flagged, and refused once
    the first is applied."""
    acc = await card(session, test_user, test_workspace)
    a = await _rows(session, test_user, test_workspace, acc, [(n, "45.00", 30 * (n - 3)) for n in (3, 4, 5)])
    b = await _rows(session, test_user, test_workspace, acc, [(n, "45.00", 3 + 30 * (n - 3)) for n in (3, 4, 5)])
    ws_id, b_ids = test_workspace.id, [r.id for r in b]
    found = _by_ids(await recognition.preview(session, ws_id))
    assert set(found) == {_key(a), _key(b)} and all(c["twin"] for c in found.values())
    await recognition.apply(session, ws_id, [r.id for r in a])
    left = (await recognition.preview(session, ws_id))["candidates"]
    assert [c["refusal"] for c in left] == [recognition.DUPLICATE]
    with pytest.raises(recognition.RecognitionRefused) as refused:
        await recognition.apply(session, ws_id, b_ids)
    assert refused.value.code == "duplicate"


@pytest.mark.asyncio
async def test_a_later_run_out_of_cadence_does_not_join_a_recognized_series(session, test_user, test_workspace):
    """3..5 of 10 applied; 6/10 eight months later (another purchase of the same store) starts its own series."""
    acc = await card(session, test_user, test_workspace)
    rows = await _rows(session, test_user, test_workspace, acc, [(n, "45.00", 30 * (n - 3)) for n in (3, 4, 5)])
    ws_id = test_workspace.id
    await recognition.apply(session, ws_id, [r.id for r in rows])
    late = await _rows(session, test_user, test_workspace, acc, [(6, "45.00", 240)])
    (one,) = (await recognition.preview(session, ws_id))["candidates"]
    assert one["apply_body"]["transaction_ids"] == ids(late)
    assert (one["extends_series_id"], one["refusal"]) == (None, None)


# A3: refunds -----------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_refund_that_names_its_parcel_is_never_proposed(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    purchase = await _rows(session, test_user, test_workspace, acc, [(n, "45.00", 30 * (n - 1)) for n in (1, 2, 3)])
    await imported(session, test_user, test_workspace, acc, f"{STORE} PARC 03/10", "20.00", date(2025, 5, 20), type_="credit")
    await imported(session, test_user, test_workspace, acc, f"{STORE} PARC 04/10", "20.00", date(2025, 6, 20), type_="credit")
    await imported(session, test_user, test_workspace, acc, f"Refund {STORE}", "20.00", date(2025, 5, 21), type_="credit")
    await session.commit()
    found = (await recognition.preview(session, test_workspace.id))["candidates"]
    assert [c["apply_body"]["transaction_ids"] for c in found] == [ids(purchase)]
    assert found[0]["estimated_total"] == Decimal("450.00")


# Undo keeps its trace ----------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_undo_keeps_the_record_and_the_purchase_can_be_applied_again(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await _rows(session, test_user, test_workspace, acc, [(n, "45.00", 30 * (n - 3)) for n in (3, 4, 5)])
    ws_id, row_ids = test_workspace.id, [r.id for r in rows]
    first = await recognition.apply(session, ws_id, row_ids)
    await recognition.undo(session, ws_id, uuid.UUID(first["series_id"]))
    second = await recognition.apply(session, ws_id, row_ids)
    records = (await session.execute(
        select(RecognizedInstallmentSeries).order_by(RecognizedInstallmentSeries.created_at, RecognizedInstallmentSeries.id)
        .execution_options(populate_existing=True)
    )).scalars().all()
    states = {str(r.series_id): r.undone_at is not None for r in records}
    assert states == {first["series_id"]: True, second["series_id"]: False}
    found = await recognition.preview(session, ws_id)
    assert [s["series_id"] for s in found["recognized"]] == [second["series_id"]]
    assert await recognition.recognized_among(session, ws_id, {uuid.UUID(first["series_id"])}) == set()


# A2: Combine -----------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_irregular_first_parcel_is_offered_and_combined_into_one_series(session, test_user, test_workspace):
    """1/10 at 110.00 (a fee on the first parcel), 2..10 at 100.00: two candidates, each offering the other.
    Combined: one series of 10, total 1,010.00, nothing still to come."""
    acc = await card(session, test_user, test_workspace)
    rows = await _rows(session, test_user, test_workspace, acc,
                       [(1, "110.00", 0)] + [(n, "100.00", 30 * (n - 1)) for n in range(2, 11)])
    ws_id, all_ids, row_ids = test_workspace.id, ids(rows), [r.id for r in rows]
    before = await everything(session, test_workspace)
    found = _by_ids(await recognition.preview(session, ws_id))
    first, rest = found[(str(rows[0].id),)], found[_key(rows[1:])]
    (offer,) = first["combine_with"]
    assert offer == rest["combine_with"][0] | {"description": offer["description"], "numbers": offer["numbers"],
                                               "others_amount": offer["others_amount"]}
    assert offer["others_amount"] == Decimal("900.00")
    assert (offer["numbers"], offer["recorded_numbers"]) == (list(range(2, 11)), list(range(1, 11)))
    assert (offer["estimated_total"], offer["remaining_count"], offer["total_is_estimate"]) == (Decimal("1010.00"), 0, False)
    assert offer["apply_body"] == {"transaction_ids": all_ids, "combine": True}
    assert await everything(session, test_workspace) == before

    # Without combine the union is not one candidate; with it the total must still be the one shown.
    with pytest.raises(recognition.RecognitionRefused, match="changed since the preview"):
        await recognition.apply(session, ws_id, row_ids)
    with pytest.raises(recognition.RecognitionRefused, match="changed since the preview"):
        await recognition.apply(session, ws_id, row_ids, Decimal("1100.00"), combine=True)
    done = await recognition.apply(session, ws_id, row_ids, Decimal("1010.00"), combine=True)
    assert (done["estimated_total"], done["remaining_count"], done["recorded_count"]) == (Decimal("1010.00"), 0, 10)
    assert await _series_state(session, done["series_id"]) == [(n, 10, Decimal("1010.00")) for n in range(1, 11)]
    found = await recognition.preview(session, ws_id)
    assert found["candidates"] == []
    assert [(s["numbers"], s["remaining_amount"]) for s in found["recognized"]] == [(list(range(1, 11)), Decimal("0"))]

    # Undo returns every row of the combined series.
    await recognition.undo(session, ws_id, uuid.UUID(done["series_id"]))
    assert await everything(session, ws_id) == before


@pytest.mark.asyncio
async def test_three_parts_combine_and_a_lump_is_measured_from_all_rows(session, test_user, test_workspace):
    """1/6 at 60.00, 2..4 at 45.00, then 5/6 at 120.00 (more than one parcel in it): three candidates, each offered
    the other two in one offer (review R2: no part left to apply alone). Combined: one series 1..5 of 6, 60 + 135 +
    120 recorded, the sixth estimated at the regular 45.00 (review R1), not at the lump."""
    acc = await card(session, test_user, test_workspace)
    rows = await _rows(session, test_user, test_workspace, acc,
                       [(1, "60.00", 0), (2, "45.00", 30), (3, "45.00", 61), (4, "45.00", 91), (5, "120.00", 122)], count=6)
    ws_id, all_ids = test_workspace.id, ids(rows)
    found = (await recognition.preview(session, ws_id))["candidates"]
    assert len(found) == 3
    assert [[o["apply_body"]["transaction_ids"] for o in c["combine_with"]] for c in found] == [[all_ids]] * 3
    seen = await recognition.combination(session, ws_id, [r.id for r in rows])
    assert (seen["recorded_amount"], seen["remaining_count"], seen["remaining_amount"], seen["estimated_total"]) == (
        Decimal("315.00"), 1, Decimal("45.00"), Decimal("360.00"))
    with pytest.raises(recognition.RecognitionRefused, match="changed since the preview"):
        await recognition.apply(session, ws_id, [r.id for r in rows], combine=True)  # no total: refused (review R7)
    done = await recognition.apply(session, ws_id, [uuid.UUID(i) for i in all_ids], Decimal("360.00"), combine=True)
    assert await _series_state(session, done["series_id"]) == [(n, 6, Decimal("360.00")) for n in range(1, 6)]


@pytest.mark.asyncio
async def test_combine_is_refused_when_the_parts_are_not_one_purchase(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    # Numbers in common: 1..3 at 45.00 and 2..3 at 300.00 (two purchases of one store and count).
    small = await _rows(session, test_user, test_workspace, acc, [(n, "45.00", 30 * (n - 1)) for n in (1, 2, 3)])
    big = await _rows(session, test_user, test_workspace, acc, [(n, "300.00", 30 * (n - 1)) for n in (2, 3)])
    # Another description, and a part a year away.
    shop = await _rows(session, test_user, test_workspace, acc, [(4, "60.00", 91)], text="Synthetic Shop")
    far = await _rows(session, test_user, test_workspace, acc, [(4, "80.00", 400)])
    ws_id = test_workspace.id
    found = _by_ids(await recognition.preview(session, ws_id))
    assert found[_key(small)]["combine_with"] == [] and found[_key(big)]["combine_with"] == []
    before = await everything(session, test_workspace)
    small, big, shop, far = ([r.id for r in part] for part in (small, big, shop, far))
    for parts in ((small, big), (small, shop), (small, far), (small,)):
        with pytest.raises(recognition.RecognitionRefused) as refused:
            await recognition.apply(session, ws_id, [i for part in parts for i in part], combine=True)
        assert refused.value.code == "not_combinable", parts
    # Part of a candidate is not a candidate.
    with pytest.raises(recognition.RecognitionRefused) as refused:
        await recognition.apply(session, ws_id, [small[0], far[0]], combine=True)
    assert refused.value.code == "changed"
    assert await everything(session, ws_id) == before


@pytest.mark.asyncio
async def test_rest_and_mcp_combine_alike(client, auth_headers, viewer_auth_headers, session, test_user, test_workspace, ext):  # noqa: F811
    acc = await card(session, test_user, test_workspace)
    rows = await _rows(session, test_user, test_workspace, acc,
                       [(1, "110.00", 0)] + [(n, "100.00", 30 * (n - 1)) for n in range(2, 5)], count=4)
    shop = await _rows(session, test_user, test_workspace, acc,
                       [(1, "75.00", 0), (2, "50.00", 30), (3, "50.00", 61)], text="Synthetic Shop", count=3)
    tool = REGISTRY["propose_recognize_installments"].handler

    body = (await client.get("/api/installments/recognition", headers=viewer_auth_headers)).json()
    store = next(c for c in body["candidates"] if c["description"].startswith(STORE) and c["combine_with"])
    offer = store["combine_with"][0]
    assert offer["estimated_total"] == "410.00" and offer["apply_body"]["combine"] is True
    no_total = await client.post("/api/installments/recognition/apply", headers=auth_headers, json=offer["apply_body"])
    assert no_total.status_code == 409 and no_total.json()["detail"]["code"] == "changed"
    request = {**offer["apply_body"], "estimated_total": offer["estimated_total"]}
    viewer = await client.post("/api/installments/recognition/apply", headers=viewer_auth_headers, json=request)
    assert viewer.status_code == 403
    partial = await client.post("/api/installments/recognition/apply", headers=auth_headers,
                                json={"transaction_ids": [str(rows[0].id)], "combine": True})
    assert partial.status_code == 409 and partial.json()["detail"]["code"] == "not_combinable"
    applied = await client.post("/api/installments/recognition/apply", headers=auth_headers, json=request)
    assert applied.status_code == 200, applied.text
    assert applied.json()["estimated_total"] == "410.00" and applied.json()["recorded_count"] == 4

    # MCP: the preview of a combination writes nothing; an internal caller cannot apply; an external one can.
    shop_ids = ids(shop)
    preview = await tool(session=session, ctx=ext, transaction_ids=shop_ids, combine=True)
    assert preview["combined"]["estimated_total"] == 175.0 and "applied" not in preview["combined"]
    assert (await tool(session=session, ctx=ext, transaction_ids=shop_ids[:1], combine=True))["error_code"] == "not_combinable"
    internal = await tool(session=session, ctx=CallContext(user_id=test_user.id, conversation_id=uuid.uuid4()),
                          transaction_ids=shop_ids, combine=True, apply=True)
    assert "applied" not in internal
    stale = await tool(session=session, ctx=ext, transaction_ids=shop_ids, combine=True, estimated_total=1.0, apply=True)
    assert stale["error_code"] == "changed"
    done = await tool(session=session, ctx=ext, transaction_ids=shop_ids, combine=True, estimated_total=175.0, apply=True)
    assert done["applied"] is True and done["estimated_total"] == 175.0
    assert await _series_state(session, done["series_id"]) == [(n, 3, Decimal("175.00")) for n in (1, 2, 3)]


# Export shapes the review listed ------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_complete_series_is_exact_not_estimated(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await _rows(session, test_user, test_workspace, acc, [(n, "50.00", 30 * (n - 1)) for n in (1, 2, 3, 4)], count=4)
    (one,) = (await recognition.preview(session, test_workspace.id))["candidates"]
    assert one["apply_body"]["transaction_ids"] == ids(rows)
    assert (one["remaining_count"], one["estimated_total"], one["total_is_estimate"]) == (0, Decimal("200.00"), False)


@pytest.mark.asyncio
async def test_amounts_within_five_percent_stay_one_run(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await _rows(session, test_user, test_workspace, acc, [(1, "100.00", 0), (2, "104.90", 30), (3, "100.33", 61)])
    found = (await recognition.preview(session, test_workspace.id))["candidates"]
    assert [c["apply_body"]["transaction_ids"] for c in found] == [ids(rows)]


@pytest.mark.asyncio
async def test_an_early_payoff_lump_in_the_export_is_offered_for_combining(session, test_user, test_workspace):
    """1..3 at 100.00, then 4/10 carrying 700.00 (the rest paid early): the lump alone would read as ten parcels of
    700.00; it is offered for combining with 1..3."""
    acc = await card(session, test_user, test_workspace)
    rows = await _rows(session, test_user, test_workspace, acc,
                       [(1, "100.00", 0), (2, "100.00", 30), (3, "100.00", 61), (4, "700.00", 91)])
    found = _by_ids(await recognition.preview(session, test_workspace.id))
    lump = found[(str(rows[3].id),)]
    assert (lump["estimated_total"], lump["remaining_count"]) == (Decimal("7000.00"), 6)
    (offer,) = lump["combine_with"]
    assert offer["apply_body"]["transaction_ids"] == ids(rows)
    # Review R1: the parcels after the lump are estimated at the regular 100.00, never at 700.00 (5,200.00).
    assert (offer["estimated_total"], offer["remaining_amount"]) == (Decimal("1600.00"), Decimal("600.00"))


@pytest.mark.asyncio
async def test_date_variation_within_20_to_40_days_and_a_gap_over_40(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    ok = await _rows(session, test_user, test_workspace, acc, [(1, "45.00", 0), (2, "45.00", 25), (3, "45.00", 63)])
    late = await _rows(session, test_user, test_workspace, acc, [(1, "45.00", 0), (2, "45.00", 45)], text="Synthetic Shop")
    found = (await recognition.preview(session, test_workspace.id))["candidates"]
    assert sorted(c["apply_body"]["transaction_ids"] for c in found) == sorted([ids(ok), [str(late[0].id)], [str(late[1].id)]])
    # 45 days for one number is out of cadence, so the two are not offered for combining either.
    assert all(c["combine_with"] == [] for c in found)


@pytest.mark.asyncio
async def test_a_repeated_number_starts_another_run(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await _rows(session, test_user, test_workspace, acc, [(2, "45.00", 0), (3, "45.00", 30), (3, "45.00", 60), (4, "45.00", 90)])
    runs = sorted(c["apply_body"]["transaction_ids"] for c in (await recognition.preview(session, test_workspace.id))["candidates"])
    assert len(runs) == 2 and sorted(sum(runs, [])) == sorted(ids(rows))


@pytest.mark.asyncio
async def test_foreign_currency_run_keeps_its_currency_and_does_not_join_brl(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    usd = await _rows(session, test_user, test_workspace, acc, [(n, "30.00", 30 * (n - 1)) for n in (1, 2)], count=3, currency="USD")
    brl = await _rows(session, test_user, test_workspace, acc, [(3, "30.00", 61)], count=3)
    found = _by_ids(await recognition.preview(session, test_workspace.id))
    usd_c = found[_key(usd)]
    assert (usd_c["currency"], usd_c["estimated_total"], usd_c["combine_with"]) == ("USD", Decimal("90.00"), [])
    assert found[(str(brl[0].id),)]["currency"] == "BRL"


def test_marker_rules_for_the_migration_note():
    assert markers.find("Synthetic Gym", "Parcela (Synthetic App): 3/4") is not None
    for notes in ("3/10", "Ref 3/10", "Imported 3/10\n", "Parcela 3/10 paid"):
        assert markers.find("Synthetic Gym", notes) is None, notes
    # The note line needs a colon; the description keyword does not.
    assert markers.find("Synthetic Gym Parcela 3/10", None) is not None
    assert markers.find("Synthetic Gym", "Parcela: 3/10") is not None


@pytest.mark.asyncio
async def test_a_synchronized_credit_with_parcel_fields_does_not_refuse_the_purchase(session, test_user, test_workspace):
    """Review R6: a bank's refund row carrying number 3 of 10 is not the same charge as the debit parcel 3/10."""
    acc = await card(session, test_user, test_workspace)
    rows = await _rows(session, test_user, test_workspace, acc, [(n, "45.00", 30 * (n - 3)) for n in (3, 4, 5)])
    await imported(session, test_user, test_workspace, acc, "Synthetic Store refund", "45.00", date(2025, 3, 10),
                   source="sync", type_="credit", installment_number=3, total_installments=10)
    await session.commit()
    (one,) = (await recognition.preview(session, test_workspace.id))["candidates"]
    assert one["apply_body"]["transaction_ids"] == ids(rows) and one["refusal"] is None
