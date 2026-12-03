"""#84 B2: detected patterns optional, each event's source, overdue occurrences described (counted tomorrow since #95).

Synthetic data only; today is 2026-11-20, checking 1,000.00, horizon 90 days (to 2027-02-18) unless stated.
"""
import uuid
from datetime import date
from decimal import Decimal

import pytest

import mcp_server.tools  # noqa: F401
from app.fork.predictive_commitments_schemas import CashflowForecastExplainedResponse
from app.schemas.forecast import CashflowForecastResponse
from app.services.cashflow_forecast_service import generate_cashflow_forecast
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork import _budget_data as data
from tests.fork import _estimate_data as edata
from tests.fork import _projection_data as pdata

DEC31 = date(2026, 12, 31)
IMPORTED = [date(2026, 8, 18), date(2026, 9, 18), date(2026, 10, 18), date(2026, 11, 18)]


@pytest.fixture
def today(monkeypatch):
    return data.pin_today(monkeypatch)


async def _checking(session, user, ws, opening="1000"):
    acct = await data.account(session, user, ws, "Checking")
    await data.txn(session, user, ws, acct, opening, date(2026, 1, 1), "credit", source="opening_balance")
    return acct


async def _named(session, user, ws, acct, amount, when, name, **extra):
    row = await data.txn(session, user, ws, acct, amount, when, **extra)
    row.description = row.payee = name
    await session.commit()
    return row


async def _monthly(session, user, ws, acct, dates=IMPORTED, name="Synthetic Store M"):
    """Four monthly 100.00 debits with no schedule and no parcel marker: a detected pattern."""
    for when in dates:
        await _named(session, user, ws, acct, "100", when, name)


async def _forecast(session, ws, days=90, burn=False, **extra):
    return await generate_cashflow_forecast(session, ws.id, horizon_days=days, include_discretionary_burn=burn,
                                            **extra)


def _at(forecast, on):
    return next(p.ending_balance for p in forecast.daily_trajectory if p.date == on)


def _sourced(forecast):
    return [
        (p.date.isoformat(), event, source)
        for p in forecast.daily_trajectory
        for event, source in zip(p.events, p.event_sources, strict=True)
    ]


def _by_source(forecast):
    return {t.source: (t.count, t.inflow, t.outflow) for t in forecast.commitments.by_source}


@pytest.mark.asyncio
async def test_detected_patterns_are_optional_and_labelled(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    await _monthly(session, test_user, test_workspace, acct)

    default = await _forecast(session, test_workspace)
    assert type(default) is CashflowForecastResponse  # upstream's body: no fork fields
    assert default.summary.projected_ending_balance == Decimal("300.00")  # 600 less three detected 100s

    explicit = await _forecast(session, test_workspace, include_detected=False)
    assert type(explicit) is CashflowForecastResponse
    assert explicit.summary.projected_ending_balance == Decimal("600.00")
    assert all(not p.events for p in explicit.daily_trajectory)

    explained = await _forecast(session, test_workspace, explain=True)
    assert type(explained) is CashflowForecastExplainedResponse
    assert [(d, s) for d, _, s in _sourced(explained)] == [
        ("2026-12-18", "detected"), ("2027-01-18", "detected"), ("2027-02-18", "detected"),
    ]
    assert _by_source(explained) == {"detected": (3, Decimal("0.00"), Decimal("300.00"))}
    assert explained.commitments.include_detected is True
    # Explaining changes no number.
    assert explained.summary == default.summary
    assert [p.ending_balance for p in explained.daily_trajectory] == [p.ending_balance for p in default.daily_trajectory]


@pytest.mark.asyncio
async def test_a_late_detected_outflow_is_labelled_late(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    await _monthly(session, test_user, test_workspace, acct,
                   [date(2026, 7, 1), date(2026, 8, 1), date(2026, 9, 1), date(2026, 10, 1)], "Synthetic Store P")
    explained = await _forecast(session, test_workspace, explain=True)
    assert {s for _, _, s in _sourced(explained)} == {"detected_late"}
    assert all("(pending)" in e for _, e, _ in _sourced(explained))


@pytest.mark.asyncio
async def test_parcels_left_of_a_detected_purchase_are_labelled(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    for number, when in enumerate([date(2026, 9, 12), date(2026, 10, 12), date(2026, 11, 12)], start=1):
        row = await _named(session, test_user, test_workspace, acct, "50", when, "Synthetic Card Store")
        row.installment_number, row.total_installments = number, 10
    await session.commit()

    explained = await _forecast(session, test_workspace, explain=True)
    assert {s for _, _, s in _sourced(explained)} == {"detected_installment"}
    assert _by_source(explained) == {"detected_installment": (3, Decimal("0.00"), Decimal("150.00"))}
    left_out = await _forecast(session, test_workspace, include_detected=False, explain=True)
    assert _sourced(left_out) == []


@pytest.mark.asyncio
async def test_each_explicit_commitment_has_its_source(session, test_user, test_workspace, today):
    b = await pdata.Base(session, test_user, test_workspace).build()
    b.savings.include_in_available = False
    await session.commit()
    rule = await data.recurring(session, test_user, test_workspace, b.checking, "80", date(2026, 11, 25))
    rule.description = "Synthetic Gym"
    await b.rule(b.checking, "200", date(2026, 12, 10), destination_account_id=b.savings.id)
    await _named(session, test_user, test_workspace, b.checking, "30", date(2026, 11, 10), "Synthetic Late",
                 status="pending")
    await _named(session, test_user, test_workspace, b.checking, "40", date(2026, 11, 28), "Synthetic Pending",
                 status="pending")
    await _named(session, test_user, test_workspace, b.checking, "50", date(2026, 12, 2), "Synthetic Ahead")
    parcel = await _named(session, test_user, test_workspace, b.checking, "60", date(2026, 12, 15),
                          "Synthetic Parcel", status="pending")
    parcel.installment_number, parcel.total_installments, parcel.installment_series_id = 2, 2, uuid.uuid4()
    await session.commit()

    for include in (True, False):
        explained = await _forecast(session, test_workspace, days=45, include_detected=include, explain=True)
        assert _sourced(explained) == [
            ("2026-11-21", "-30.00 Synthetic Late", "overdue_row"),
            ("2026-11-25", "-80.00 Synthetic Gym", "schedule"),
            ("2026-11-28", "-40.00 Synthetic Pending", "pending_row"),
            ("2026-12-02", "-50.00 Synthetic Ahead", "future_row"),
            ("2026-12-10", "-200.00 Synthetic recurring", "transfer_schedule"),
            ("2026-12-15", "-60.00 Synthetic Parcel", "installment"),
            ("2026-12-25", "-80.00 Synthetic Gym", "schedule"),
        ]
        assert explained.commitments.include_detected is include
        assert _by_source(explained)["schedule"] == (2, Decimal("0.00"), Decimal("160.00"))


@pytest.mark.asyncio
async def test_overdue_occurrences_count_tomorrow_and_are_described(session, test_user, test_workspace, today):
    b = await pdata.Base(session, test_user, test_workspace).build()
    rent = await data.recurring(session, test_user, test_workspace, b.checking, "120", date(2026, 11, 10))
    rent.auto_generate = False
    await data.recurring(session, test_user, test_workspace, b.checking, "300", date(2026, 11, 15), txn_type="credit")
    # On an account left out of available money: the Cash Flow lists it, the forecast does not.
    b.savings.include_in_available = False
    await data.recurring(session, test_user, test_workspace, b.savings, "70", date(2026, 11, 12))
    # A transfer into that reserve, due 18 Nov: money leaving what the forecast follows.
    await b.rule(b.checking, "200", date(2026, 11, 18), destination_account_id=b.savings.id)
    await session.commit()

    default = await _forecast(session, test_workspace, days=45)
    explained = await _forecast(session, test_workspace, days=45, explain=True)
    # #95 (Q52): November's count tomorrow too (980.00 under Q12, less 120 + 300 - 200).
    assert _at(default, DEC31) == _at(explained, DEC31) == Decimal("960.00")
    overdue = explained.commitments.overdue
    assert (overdue.count, overdue.inflow, overdue.outflow, overdue.transfer, overdue.oldest_date) == (
        3, Decimal("300"), Decimal("320"), Decimal("0"), "2026-11-10",
    )


@pytest.mark.asyncio
async def test_a_transfer_between_followed_accounts_is_reported_apart(session, test_user, test_workspace, today):
    b = await pdata.Base(session, test_user, test_workspace).build()
    await b.rule(b.checking, "200", date(2026, 11, 18), destination_account_id=b.savings.id)
    overdue = (await _forecast(session, test_workspace, explain=True)).commitments.overdue
    assert (overdue.count, overdue.inflow, overdue.outflow, overdue.transfer) == (
        1, Decimal("0"), Decimal("0"), Decimal("200"),
    )


@pytest.mark.asyncio
async def test_no_overdue_reports_none(session, test_user, test_workspace, today):
    await _checking(session, test_user, test_workspace)
    assert (await _forecast(session, test_workspace, explain=True)).commitments.overdue is None


@pytest.mark.asyncio
async def test_the_burn_is_reported_as_the_estimate(session, test_user, test_workspace, today):
    acct = await _checking(session, test_user, test_workspace)
    await _named(session, test_user, test_workspace, acct, "90", date(2026, 10, 1), "Synthetic Cafe")
    explained = await _forecast(session, test_workspace, burn=True, explain=True)
    assert explained.summary.total_projected_discretionary == Decimal("90.00")
    assert _by_source(explained)["estimate"] == (0, Decimal("0.00"), Decimal("90.00"))


@pytest.mark.asyncio
async def test_explain_keeps_the_chosen_estimate_explanation(session, test_user, test_workspace, today):
    await _checking(session, test_user, test_workspace)
    await edata.settings(session, test_workspace, method="fixed", fixed=Decimal("300"))
    explained = await _forecast(session, test_workspace, burn=True, explain=True)
    assert explained.discretionary_estimate is not None
    assert explained.discretionary_estimate.method == "fixed"
    assert "estimate" in _by_source(explained)


@pytest.mark.asyncio
async def test_rest_parameters_and_horizon(client, auth_headers):
    url = "/api/forecast/cashflow?include_discretionary=false"
    plain = (await client.get(url, headers=auth_headers)).json()
    assert "commitments" not in plain and "event_sources" not in plain["daily_trajectory"][0]

    explained = await client.get(url + "&include_detected=false&explain=true&horizon_days=730", headers=auth_headers)
    assert explained.status_code == 200
    body = explained.json()
    assert body["commitments"]["include_detected"] is False
    assert body["commitments"]["overdue"] is None
    assert len(body["daily_trajectory"]) == 731
    assert body["daily_trajectory"][0]["event_sources"] == []

    too_far = await client.get(url + "&horizon_days=731", headers=auth_headers)
    assert too_far.status_code == 422


@pytest.mark.asyncio
async def test_mcp_parameters_and_horizon(session, test_user, today):
    tool = REGISTRY["get_cashflow_forecast"]
    props = tool.parameters["properties"]
    assert props["horizon_days"]["maximum"] == 730
    assert props["include_detected"]["default"] is True and props["explain"]["default"] is False
    assert "24 months" in tool.description and "include_detected=false" in tool.description

    ctx = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4())
    plain = await tool.handler(session=session, ctx=ctx, horizon_days=30, include_discretionary=False)
    assert "commitments" not in plain
    result = await tool.handler(session=session, ctx=ctx, horizon_days=730, include_discretionary=False,
                                include_detected=False, explain=True)
    assert len(result["daily_trajectory"]) == 731
    assert result["commitments"]["include_detected"] is False
