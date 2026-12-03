"""#121: purchase total and early payoff, cross-account combine, settlement, stale pending parcels, stopped
detected payments. Synthetic data only; recognition never changes a posted amount, date, account or status."""
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

import mcp_server.tools  # noqa: F401
from app.core.app_clock import app_today
from app.fork import installment_recognition as recognition
from app.fork import installment_settlement as settlement
from app.fork.models import RecognizedInstallmentSeries
from app.models.transaction import Transaction
from app.services.cashflow_forecast_service import generate_cashflow_forecast
from app.services.recurring_detector_service import detect_recurring_patterns
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork import _budget_data as data
from tests.fork._delete_data import card
from tests.fork.test_installment_recognition import STORE, _month, everything, imported

D = Decimal


async def _purchase(session, user, ws, acc, amounts, count, text=STORE, start=date(2025, 3, 8), numbers=None, accounts=None):
    rows = []
    for i, amount in enumerate(amounts):
        n = (numbers or list(range(1, len(amounts) + 1)))[i]
        rows.append(await imported(
            session, user, ws, (accounts or [acc] * len(amounts))[i], f"{text} PARC {n:02d}/{count}", amount,
            _month(start, i),
        ))
    await session.commit()
    return rows


async def _combine_lump(session, ws, regular_amount):
    """The regular parcels and the payment covering several are two candidates; the preview offers them combined."""
    found = (await recognition.preview(session, ws.id))["candidates"]
    regular = next(c for c in found if c["recorded_count"] == 2 or c["parcel_amount"] == regular_amount)
    return found, regular["combine_with"][0]


@pytest.mark.asyncio
async def test_early_payoff_a_with_the_total_known_leaves_nothing(session, test_user, test_workspace):
    # 160 in four of 40; recorded 40, 40 and 80 (the 80 covers two parcels, marked 3/4).
    acc = await card(session, test_user, test_workspace)
    rows = await _purchase(session, test_user, test_workspace, acc, ["40.00", "40.00", "80.00"], 4)
    row_ids = [r.id for r in rows]
    before = await everything(session, test_workspace)

    _, offer = await _combine_lump(session, test_workspace, D("40.00"))
    # Without a total the marker alone says one parcel is left (never made up from nothing), and the total is only
    # offered: nothing is applied on its own.
    assert offer["suggested_total"] == D("160.00")
    assert await everything(session, test_workspace) == before

    done = await recognition.apply(session, test_workspace.id, row_ids, offer["estimated_total"], combine=True,
                                   purchase_total=D("160.00"))
    assert (done["remaining_count"], done["remaining_amount"], done["estimated_total"]) == (0, D("0.00"), D("160.00"))
    assert done["total_is_estimate"] is False
    after = await everything(session, test_workspace)
    # Only the installment fields changed: amounts, dates and statuses are the ones before.
    assert [(r[1], r[2], r[3], r[4]) for r in after] == [(r[1], r[2], r[3], r[4]) for r in before]
    listed = (await recognition.preview(session, test_workspace.id))["recognized"][0]
    assert (listed["remaining_amount"], listed["remaining_count"], listed["known_total"]) == (D("0.00"), 0, D("160.00"))


@pytest.mark.asyncio
async def test_early_payoff_b_an_old_marker_makes_no_new_payment(session, test_user, test_workspace):
    # 80 in four of 20; 20 and 60 recorded, the 60 under an old marker (2/4): no second 20 is inferred.
    acc = await card(session, test_user, test_workspace)
    rows = await _purchase(session, test_user, test_workspace, acc, ["20.00", "60.00"], 4)
    row_ids = [r.id for r in rows]
    found = (await recognition.preview(session, test_workspace.id))["candidates"]
    offer = next(c for c in found if c["parcel_amount"] == D("20.00"))["combine_with"][0]
    assert offer["suggested_total"] == D("80.00")
    done = await recognition.apply(session, test_workspace.id, row_ids, offer["estimated_total"], combine=True,
                                   purchase_total=D("80.00"))
    assert (done["remaining_count"], done["remaining_amount"]) == (0, D("0.00"))


@pytest.mark.asyncio
async def test_a_total_below_what_is_recorded_never_leaves_a_negative_remaining(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await _purchase(session, test_user, test_workspace, acc, ["40.00", "40.00"], 4)
    row_ids = [r.id for r in rows]
    done = await recognition.apply(session, test_workspace.id, row_ids, purchase_total=D("50.00"))
    assert (done["remaining_amount"], done["estimated_total"]) == (D("0.00"), D("80.00"))


@pytest.mark.asyncio
async def test_a_cross_account_purchase_combines_and_each_row_keeps_its_account(session, test_user, test_workspace):
    ws_id = test_workspace.id
    first = await card(session, test_user, test_workspace)
    second = await card(session, test_user, test_workspace, "Synthetic Other Card")
    # Parcels 1, 2, 4 from one account, parcel 3 from another.
    rows = []
    for n, acc in ((1, first), (2, first), (3, second), (4, first)):
        rows.append(await imported(session, test_user, test_workspace, acc, f"{STORE} PARC {n:02d}/6", "40.00",
                                   _month(date(2025, 3, 8), n - 1)))
    await session.commit()
    accounts = {r.id: acc.id for r, acc in zip(rows, (first, first, second, first))}
    found = (await recognition.preview(session, ws_id))["candidates"]
    assert len(found) == 2
    offer = next(c for c in found if c["account"] == "Synthetic Card")["combine_with"]
    cross = [o for o in offer if o["cross_account"]]
    assert cross and cross[0]["apply_body"]["cross_account"] is True
    body = cross[0]["apply_body"]
    # Without the flag the combination is refused.
    with pytest.raises(recognition.RecognitionRefused):
        await recognition.apply(session, ws_id, [uuid.UUID(i) for i in body["transaction_ids"]],
                                cross[0]["estimated_total"], combine=True)
    done = await recognition.apply(
        session, ws_id, [uuid.UUID(i) for i in body["transaction_ids"]], cross[0]["estimated_total"],
        combine=True, cross_account=True,
    )
    assert done["numbers"] == [1, 2, 3, 4] and sorted(done["accounts"]) == ["Synthetic Card", "Synthetic Other Card"]
    for row in (await session.execute(select(Transaction).where(Transaction.id.in_(accounts)))).scalars():
        assert row.account_id == accounts[row.id]


async def _recognized(session, user, ws, acc, statuses, count=4, amount="50.00", total=None):
    """A recognized purchase: first parcels posted as `statuses` says, dated around today."""
    today = app_today()
    rows = []
    for i, status in enumerate(statuses):
        row = await imported(session, user, ws, acc, f"{STORE} PARC {i + 1:02d}/{count}", amount,
                             today + timedelta(days=30 * (i - 1)))
        row.status = status
        rows.append(row)
    await session.commit()
    run = await recognition.apply(session, ws.id, [r.id for r in rows], purchase_total=total)
    return rows, uuid.UUID(run["series_id"])


@pytest.mark.asyncio
async def test_stale_pending_parcels_are_flagged_and_cancelled_only_on_confirm(session, test_user, test_workspace):
    ws_id = test_workspace.id
    acc = await card(session, test_user, test_workspace)
    # 100 posted of 200 and pending future parcels; the user says the purchase is 100: paid already.
    rows, series = await _recognized(session, test_user, test_workspace, acc, ["posted", "posted", "pending", "pending"],
                                     total=D("100.00"))
    state = await settlement.settlement_state(session, ws_id)
    assert len(state) == 1 and state[0]["reason"] == "paid_to_total"
    stale = state[0]["stale"]
    assert [s["installment_number"] for s in stale] == [3, 4]
    posted = [r.id for r in rows[:2]]
    before = await everything(session, test_workspace)
    assert (await settlement.preview_stale(session, ws_id, series))["stale"] == stale
    assert await everything(session, test_workspace) == before  # flagging deletes nothing

    with pytest.raises(settlement.SettlementRefused):  # a different set is refused
        await settlement.cancel_stale(session, ws_id, series, [uuid.UUID(stale[0]["id"])])
    with pytest.raises(settlement.SettlementRefused):  # a posted parcel is never one of them
        await settlement.cancel_stale(session, ws_id, series, posted)
    assert await everything(session, test_workspace) == before

    done = await settlement.cancel_stale(session, ws_id, series, [uuid.UUID(s["id"]) for s in stale])
    assert done["cancelled"]
    left = (await session.execute(select(Transaction.id, Transaction.status, Transaction.amount)
                                  .where(Transaction.workspace_id == ws_id))).all()
    assert sorted(r[0] for r in left) == sorted(posted) and all(r[1] == "posted" for r in left)


@pytest.mark.asyncio
async def test_nothing_is_flagged_without_a_total_or_settlement(session, test_user, test_workspace):
    ws_id = test_workspace.id
    acc = await card(session, test_user, test_workspace)
    _, series = await _recognized(session, test_user, test_workspace, acc, ["posted", "posted", "pending", "pending"])
    assert await settlement.settlement_state(session, ws_id) == []
    done = await settlement.settle(session, ws_id, series)
    assert done["settled"] and [s["installment_number"] for s in done["stale"]] == [3, 4]
    with pytest.raises(settlement.SettlementRefused):
        await settlement.settle(session, ws_id, series)  # already settled
    assert (await settlement.unsettle(session, ws_id, series))["settled"] is False
    assert await settlement.settlement_state(session, ws_id) == []


@pytest.mark.asyncio
async def test_settle_refuses_a_series_not_recognized_here(session, test_user, test_workspace):
    with pytest.raises(settlement.SettlementRefused) as caught:
        await settlement.settle(session, test_workspace.id, uuid.uuid4())
    assert caught.value.code == "not_recognized"


@pytest.fixture
def today(monkeypatch):
    return data.pin_today(monkeypatch)


async def _checking(session, user, ws):
    acct = await data.account(session, user, ws, "Checking")
    await data.txn(session, user, ws, acct, "1000", date(2026, 1, 1), "credit", source="opening_balance")
    return acct


async def _imported_parcels(session, user, ws, acct):
    for i, when in enumerate([date(2026, 9, 12), date(2026, 10, 12), date(2026, 11, 12)]):
        row = await data.txn(session, user, ws, acct, "50", when)
        row.description = row.payee = "Synthetic Card Store"
        row.notes = f"Parcela (Meu Dinheiro): {i + 1}/10"
        row.source = "ofx"
    await session.commit()


def _events(forecast, word):
    return [e for p in forecast.daily_trajectory for e in p.events if word in e]


@pytest.mark.asyncio
async def test_a_settled_purchase_projects_no_more_parcels_and_explain_says_why(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    await _imported_parcels(session, test_user, test_workspace, acct)
    base = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=90, include_discretionary_burn=False)
    assert len(_events(base, "Card Store")) == 3  # the markers alone leave 7 parcels, a month apart

    pool = (await session.execute(select(Transaction).where(Transaction.description == "Synthetic Card Store"))).scalars().all()
    run = await recognition.apply(session, test_workspace.id, [r.id for r in pool])
    series = uuid.UUID(run["series_id"])
    await settlement.settle(session, test_workspace.id, series)

    settled = await generate_cashflow_forecast(
        session, test_workspace.id, horizon_days=90, include_discretionary_burn=False, explain=True
    )
    assert _events(settled, "Card Store") == []
    assert [(s.name, s.reason) for s in settled.commitments.stopped] == [("Synthetic Card Store", "settled")]  # ty: ignore[missing-attribute]

    await settlement.unsettle(session, test_workspace.id, series)
    again = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=90, include_discretionary_burn=False)
    assert len(_events(again, "Card Store")) == 3


@pytest.mark.asyncio
async def test_a_stopped_pattern_leaves_the_forecast_and_the_rest_stays(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    for name in ("Synthetic Gym", "Synthetic Club"):
        for month in (8, 9, 10, 11):
            row = await data.txn(session, test_user, test_workspace, acct, "100", date(2026, month, 15))
            row.description = row.payee = name
    await session.commit()
    base = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=90, include_discretionary_burn=False)
    assert _events(base, "Synthetic Gym") and _events(base, "Synthetic Club")

    patterns = await detect_recurring_patterns(
        session, test_workspace.id, min_occurrences=2, lookback_days=180, reference_date=date(2026, 11, 20)
    )
    key = next(i.normalized_key for i in patterns.items if "gym" in i.normalized_key.lower())
    await settlement.suppress(session, test_workspace.id, key, "outflow")
    await settlement.suppress(session, test_workspace.id, key, "outflow")  # idempotent
    assert len(await settlement.list_suppressed(session, test_workspace.id)) == 1

    stopped = await generate_cashflow_forecast(
        session, test_workspace.id, horizon_days=90, include_discretionary_burn=False, explain=True
    )
    assert _events(stopped, "Synthetic Gym") == [] and _events(stopped, "Synthetic Club")
    assert [s.reason for s in stopped.commitments.stopped] == ["stopped"]  # ty: ignore[missing-attribute]
    plain = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=90, include_discretionary_burn=False)
    assert plain.model_dump().keys() == base.model_dump().keys()  # upstream's body is unchanged without explain

    await settlement.unsuppress(session, test_workspace.id, key, "outflow")
    back = await generate_cashflow_forecast(session, test_workspace.id, horizon_days=90, include_discretionary_burn=False)
    assert _events(back, "Synthetic Gym")


@pytest.mark.asyncio
async def test_mcp_settle_and_stop_preview_then_apply(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    _, series = await _recognized(session, test_user, test_workspace, acc, ["posted", "posted", "pending", "pending"])
    external = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)
    internal = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=False)
    settle = REGISTRY["propose_settle_installments"].handler
    stop = REGISTRY["propose_stop_detected_payment"].handler

    listed = await settle(session=session, ctx=external)
    assert listed == {"series": []}
    preview = await settle(session=session, ctx=external, series_id=str(series), action="settle", purchase_total=100)
    assert "preview" in preview
    assert (await settlement.settlement_state(session, test_workspace.id)) == []  # a preview writes nothing
    refused = await settle(session=session, ctx=internal, series_id=str(series), action="settle", apply=True)
    assert "preview" in refused  # an internal caller never applies
    done = await settle(session=session, ctx=external, series_id=str(series), action="settle", purchase_total=100, apply=True)
    assert done["settled"] is True and done["known_total"] == 100.0
    cancelled = await settle(session=session, ctx=external, series_id=str(series), action="cancel_stale",
                             transaction_ids=[s["id"] for s in done["stale"]], apply=True)
    assert cancelled["cancelled"] is True

    assert (await stop(session=session, ctx=external))["stopped"] == []
    assert "proposal" in await stop(session=session, ctx=external, normalized_key="Synthetic Gym", direction="outflow")
    applied = await stop(session=session, ctx=external, normalized_key="Synthetic Gym", direction="outflow", apply=True)
    assert applied["suppressed"] is True
    assert (await stop(session=session, ctx=external))["stopped"][0]["normalized_key"] == "synthetic gym"
    assert RecognizedInstallmentSeries is not None


@pytest.mark.asyncio
async def test_the_next_statement_of_a_cross_account_purchase_joins_its_series(session, test_user, test_workspace):
    ws_id = test_workspace.id
    first = await card(session, test_user, test_workspace)
    second = await card(session, test_user, test_workspace, "Synthetic Other Card")
    for n, acc in ((1, first), (2, first), (3, second)):
        await imported(session, test_user, test_workspace, acc, f"{STORE} PARC {n:02d}/6", "40.00", _month(date(2025, 3, 8), n - 1))
    await session.commit()
    found = (await recognition.preview(session, ws_id))["candidates"]
    cross = next(o for c in found for o in c["combine_with"] if o["cross_account"])
    done = await recognition.apply(session, ws_id, [uuid.UUID(i) for i in cross["apply_body"]["transaction_ids"]],
                                   cross["estimated_total"], combine=True, cross_account=True)
    await imported(session, test_user, test_workspace, second, f"{STORE} PARC 04/6", "40.00", _month(date(2025, 3, 8), 3))
    await session.commit()
    (next_one,) = (await recognition.preview(session, ws_id))["candidates"]
    assert next_one["extends_series_id"] == done["series_id"]


@pytest.mark.asyncio
async def test_a_zero_total_is_refused_and_a_total_can_be_cleared(session, test_user, test_workspace):
    ws_id = test_workspace.id
    acc = await card(session, test_user, test_workspace)
    _, series = await _recognized(session, test_user, test_workspace, acc, ["posted", "posted", "pending", "pending"])
    with pytest.raises(settlement.SettlementRefused):
        await settlement.settle(session, ws_id, series, D("0"))
    await settlement.settle(session, ws_id, series, D("100.00"))
    assert (await settlement.unsettle(session, ws_id, series))["reason"] == "paid_to_total"  # the total still holds
    cleared = await settlement.unsettle(session, ws_id, series, clear_total=True)
    assert (cleared["reason"], cleared["known_total"]) == (None, None)


@pytest.mark.asyncio
async def test_remaining_parcels_round_up_and_an_mcp_combine_applies_the_figure_it_previewed(session, test_user, test_workspace):
    acc = await card(session, test_user, test_workspace)
    rows = await _purchase(session, test_user, test_workspace, acc, ["100.00", "100.00", "350.00"], 10)
    row_ids = [r.id for r in rows]
    ws_id = test_workspace.id
    found = (await recognition.preview(session, ws_id))["candidates"]
    offer = next(c for c in found if c["parcel_amount"] == D("100.00"))["combine_with"][0]
    shown = await recognition.combination(session, ws_id, row_ids, purchase_total=D("1000.00"))
    assert (shown["remaining_amount"], shown["remaining_count"]) == (D("450.00"), 5)  # 4.5 parcels left: 5
    # The figure the MCP preview showed (with the total) is accepted, as is the list's (without it).
    done = await recognition.apply(session, ws_id, row_ids, shown["estimated_total"], combine=True, purchase_total=D("1000.00"))
    assert done["remaining_count"] == 5 and offer["estimated_total"] != shown["estimated_total"]
