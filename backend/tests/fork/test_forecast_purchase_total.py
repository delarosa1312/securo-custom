"""#138: when the user gave an installment purchase's total, the forecast projects only the total minus the recorded
payments, never negative (detected patterns and pending parcel rows). Without a total nothing changes.
Synthetic data; today is 2026-11-20, checking opened with 1,000.00."""
import uuid
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient

import mcp_server.tools  # noqa: F401
from app.fork.models import RecognizedInstallmentSeries
from app.services.cashflow_forecast_service import generate_cashflow_forecast
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork import _budget_data as data

D = Decimal
NAME = "Synthetic Card Store"


@pytest.fixture
def today(monkeypatch):
    return data.pin_today(monkeypatch)


async def _checking(session, user, ws):
    acct = await data.account(session, user, ws, "Checking")
    await data.txn(session, user, ws, acct, "1000", date(2026, 1, 1), "credit", source="opening_balance")
    return acct


async def _purchase(session, user, ws, acct, parcels, count, total=None, name=NAME, recognized=True):
    """parcels: (number, amount, date, status). A series of ours; ``total`` is the purchase total the user gave."""
    series = uuid.uuid4()
    for number, amount, when, status in parcels:
        row = await data.txn(session, user, ws, acct, amount, when, status=status)
        row.description = row.payee = name
        row.installment_series_id, row.installment_number, row.total_installments = series, number, count
        row.installment_total_amount = D(total) if total else D(amount) * count
    if recognized:
        session.add(RecognizedInstallmentSeries(
            id=uuid.uuid4(), workspace_id=ws.id, series_id=series, known_total=D(total) if total else None,
        ))
    await session.commit()
    return series


def _paid(*pairs):
    return [(n, a, date(2026, 8 + n - 1, 12), "posted") for n, a in pairs]


async def _forecast(session, ws, **kw):
    return await generate_cashflow_forecast(session, ws.id, horizon_days=365, include_discretionary_burn=False, **kw)


def _events(forecast, word=NAME):
    return [(p.date.isoformat(), e) for p in forecast.daily_trajectory for e in p.events if word in e]


@pytest.mark.asyncio
async def test_early_payoff_a_projects_nothing(session, test_user, test_workspace, today):
    """160 in four; paid 40, 40 and 80 (the 80 covered two parcels)."""
    acct = await _checking(session, test_user, test_workspace)
    await _purchase(session, test_user, test_workspace, acct, _paid((1, "40"), (2, "40"), (3, "80")), 4, total="160")
    assert _events(await _forecast(session, test_workspace)) == []


@pytest.mark.asyncio
async def test_early_payoff_b_projects_nothing_from_its_pending_parcels(session, test_user, test_workspace, today):
    """80 in four; paid 20 and 60, two pending parcels of 30 left on the books: the total is paid, they project 0."""
    acct = await _checking(session, test_user, test_workspace)
    parcels = _paid((1, "20"), (2, "60")) + [
        (3, "30", date(2026, 12, 12), "pending"), (4, "30", date(2027, 1, 12), "pending"),
    ]
    await _purchase(session, test_user, test_workspace, acct, parcels, 4, total="80")
    forecast = await _forecast(session, test_workspace)
    assert _events(forecast) == []
    assert forecast.summary.projected_ending_balance == D("1000") - D("80")  # only what was paid


@pytest.mark.asyncio
async def test_a_pattern_with_a_given_total_projects_total_minus_paid_in_order(session, test_user, test_workspace, today):
    """10 parcels of 50, three paid (150). Total 175 leaves 25: one parcel of 25.00, then nothing."""
    acct = await _checking(session, test_user, test_workspace)
    await _purchase(session, test_user, test_workspace, acct, _paid((1, "50"), (2, "50"), (3, "50")), 10, total="175")
    assert _events(await _forecast(session, test_workspace)) == [("2026-12-12", "-25.00 " + NAME)]


@pytest.mark.asyncio
async def test_a_pattern_total_covering_two_and_a_half_parcels(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    await _purchase(session, test_user, test_workspace, acct, _paid((1, "50"), (2, "50"), (3, "50")), 10, total="275")
    assert [e for _, e in _events(await _forecast(session, test_workspace))] == [
        "-50.00 " + NAME, "-50.00 " + NAME, "-25.00 " + NAME,
    ]


@pytest.mark.asyncio
async def test_without_a_given_total_the_pattern_is_unchanged(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    await _purchase(session, test_user, test_workspace, acct, _paid((1, "50"), (2, "50"), (3, "50")), 10)  # recognized, no total
    await _purchase(
        session, test_user, test_workspace, acct, [(n, "20", date(2026, 8 + n - 1, 9), "posted") for n in (1, 2, 3)], 10,
        name="Synthetic Other Store", recognized=False,
    )
    forecast = await _forecast(session, test_workspace)
    assert len(_events(forecast)) == 7 and {e for _, e in _events(forecast)} == {"-50.00 " + NAME}
    assert len(_events(forecast, "Other Store")) == 7


@pytest.mark.asyncio
async def test_a_total_larger_than_the_parcels_cover_is_not_invented(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    await _purchase(session, test_user, test_workspace, acct, _paid((1, "50"), (2, "50"), (3, "50")), 4, total="900")
    assert [e for _, e in _events(await _forecast(session, test_workspace))] == ["-50.00 " + NAME]  # one parcel left


@pytest.mark.asyncio
async def test_pending_parcel_rows_stop_at_the_total_and_the_last_takes_the_rest(session, test_user, test_workspace, today):
    """Total 100, paid 40: 60 left over pending rows of 40, 40, 40 -> 40, 20 and nothing."""
    acct = await _checking(session, test_user, test_workspace)
    parcels = _paid((1, "40")) + [
        (2, "40", date(2026, 12, 12), "pending"), (3, "40", date(2027, 1, 12), "pending"),
        (4, "40", date(2027, 2, 12), "pending"),
    ]
    await _purchase(session, test_user, test_workspace, acct, parcels, 4, total="100")
    forecast = await _forecast(session, test_workspace)
    assert _events(forecast) == [("2026-12-12", "-40.00 " + NAME), ("2027-01-12", "-20.00 " + NAME)]
    assert forecast.summary.projected_ending_balance == D("1000") - D("40") - D("60")


@pytest.mark.asyncio
async def test_pending_rows_without_a_given_total_project_as_before(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    parcels = _paid((1, "40")) + [(2, "40", date(2026, 12, 12), "pending"), (3, "40", date(2027, 1, 12), "pending")]
    await _purchase(session, test_user, test_workspace, acct, parcels, 3)
    assert len(_events(await _forecast(session, test_workspace))) == 2


@pytest.mark.asyncio
async def test_a_due_pending_parcel_uses_the_remainder_once(session, test_user, test_workspace, today):
    """10 x 50, three posted, parcel 4 pending and dated before today, total 200: 50 left, projected once (the row
    counts tomorrow); the pattern adds nothing."""
    acct = await _checking(session, test_user, test_workspace)
    parcels = _paid((1, "50"), (2, "50"), (3, "50")) + [(4, "50", date(2026, 11, 12), "pending")]
    await _purchase(session, test_user, test_workspace, acct, parcels, 10, total="200")
    assert _events(await _forecast(session, test_workspace)) == [("2026-11-21", "-50.00 " + NAME)]


@pytest.mark.asyncio
async def test_the_cap_does_not_depend_on_other_charges_in_the_detectors_average(session, test_user, test_workspace, today):
    """An older 110 charge at the same store pulls the detector's average to 60; 50 is left of a 300 total."""
    acct = await _checking(session, test_user, test_workspace)
    older = await data.txn(session, test_user, test_workspace, acct, "110", date(2026, 6, 3))
    older.description = older.payee = NAME
    parcels = [(n, "50", date(2026, 6 + n, 12), "posted") for n in range(1, 6)]
    await _purchase(session, test_user, test_workspace, acct, parcels, 10, total="300")
    assert [e for _, e in _events(await _forecast(session, test_workspace))] == ["-50.00 " + NAME]


@pytest.mark.asyncio
async def test_a_posted_parcel_dated_later_is_projected_not_paid(session, test_user, test_workspace, today):
    """6 x 50, total 300; parcels 1-3 posted, parcel 4 imported as posted but dated 12-12: it projects by its row, and
    the pattern still projects the two parcels after it, as without the total."""
    acct = await _checking(session, test_user, test_workspace)
    parcels = _paid((1, "50"), (2, "50"), (3, "50")) + [(4, "50", date(2026, 12, 12), "posted")]
    await _purchase(session, test_user, test_workspace, acct, parcels, 6, total="300")
    assert len(_events(await _forecast(session, test_workspace))) == 3


@pytest.mark.asyncio
async def test_rest_mcp_and_explain_agree(client: AsyncClient, auth_headers, session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    await _purchase(session, test_user, test_workspace, acct, _paid((1, "50"), (2, "50"), (3, "50")), 10, total="175")
    ws_id = test_workspace.id
    rest = (await client.get("/api/forecast/cashflow?horizon_days=365&include_discretionary=false&explain=true", headers=auth_headers)).json()
    ctx = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)
    mcp = await REGISTRY["get_cashflow_forecast"].handler(
        session=session, ctx=ctx, horizon_days=365, include_discretionary=False, explain=True,
    )
    direct = await _forecast(session, test_workspace, explain=True)
    for body in (rest, mcp, direct.model_dump(mode="json")):
        installment = [s for s in body["commitments"]["by_source"] if s["source"] == "detected_installment"]
        assert [(s["count"], D(str(s["outflow"]))) for s in installment] == [(1, D("25.00"))]
    assert ws_id
