"""#88: schedules repeating every N periods (`interval`, migration f006). Synthetic data; today pinned.

The issue's example: "Synthetic Licence" 300.00 yearly, interval 2, from 2027-03-15: occurrences 2027-03-15 and
2029-03-15 through 2030, in generation, every projection and the predictive forecast. Existing rules (interval 1)
are unchanged.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio

import mcp_server.tools  # noqa: F401
from app.fork import recurring_lifecycle
from app.fork import recurring_series as series
from app.fork.recurring_interval import cadence
from app.models.recurring_transaction import RecurringTransaction
from app.schemas.recurring_transaction import RecurringTransactionUpdate
from app.services import recurring_transaction_service as service
from app.services import transaction_calendar_service
from app.services.cashflow_forecast_service import _FREQUENCY_TO_CADENCE, generate_cashflow_forecast
from app.services.recurring_detector_service import CadenceEnum
from mcp_server.auth import CallContext
from mcp_server.registry import REGISTRY
from tests.fork._budget_data import pin_today
from tests.fork._lifecycle_data import linked_rows
from tests.fork._transfer_data import account

LICENCE = "Synthetic Licence"
EXPECTED = [date(2027, 3, 15), date(2029, 3, 15)]


@pytest_asyncio.fixture
async def ext_ctx(test_user) -> CallContext:
    return CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)


@pytest_asyncio.fixture
async def today(monkeypatch):
    return pin_today(monkeypatch)


async def _create(client, headers, acc, **over):
    body = {
        "description": LICENCE, "amount": "300.00", "currency": acc.currency, "type": "debit",
        "frequency": "yearly", "interval": 2, "start_date": "2027-03-15", "account_id": str(acc.id), **over,
    }
    body = {key: value for key, value in body.items() if value is not None}  # None: left out
    r = await client.post("/api/recurring-transactions", json=body, headers=headers)
    assert r.status_code in (200, 201), r.text
    return r.json()


def test_stepping_keeps_upstreams_month_end_and_leap_day_rules():
    every = service.get_occurrences_in_range
    assert every(date(2027, 3, 15), "yearly", None, date(2027, 1, 1), date(2031, 1, 1), interval=2) == EXPECTED
    # Day 31 every other month clamps in a short month and comes back.
    assert every(date(2027, 1, 31), "monthly", None, date(2027, 1, 1), date(2027, 12, 1), intended_day=31, interval=2) == [
        date(2027, 1, 31), date(2027, 3, 31), date(2027, 5, 31), date(2027, 7, 31), date(2027, 9, 30), date(2027, 11, 30),
    ]
    assert every(date(2028, 2, 29), "yearly", None, date(2028, 1, 1), date(2037, 1, 1), intended_day=29, interval=4) == [
        date(2028, 2, 29), date(2032, 2, 29), date(2036, 2, 29),
    ]
    assert every(date(2027, 1, 4), "weekly", None, date(2027, 1, 1), date(2027, 2, 1), interval=3) == [
        date(2027, 1, 4), date(2027, 1, 25),
    ]
    # Interval 1 is upstream's schedule.
    assert every(date(2027, 3, 15), "yearly", None, date(2027, 1, 1), date(2031, 1, 1)) == [
        date(2027, 3, 15), date(2028, 3, 15), date(2029, 3, 15), date(2030, 3, 15),
    ]


def test_predictive_cadence_of_an_interval():
    assert cadence("yearly", 1, _FREQUENCY_TO_CADENCE) == CadenceEnum.ANNUAL
    assert cadence("monthly", 3, _FREQUENCY_TO_CADENCE) == CadenceEnum.QUARTERLY
    assert cadence("quarterly", 2, _FREQUENCY_TO_CADENCE) == CadenceEnum.SEMI_ANNUAL
    assert cadence("weekly", 2, _FREQUENCY_TO_CADENCE) == CadenceEnum.BI_WEEKLY
    assert cadence("yearly", 2, _FREQUENCY_TO_CADENCE) is None  # no detected item is taken for a biennial rule


@pytest.mark.asyncio
async def test_the_issue_example_in_every_view(client, auth_headers, session, test_user, test_workspace, today):
    acc = await account(session, test_user, test_workspace, "Checking", opening="5000.00")
    await session.commit()
    created = await _create(client, auth_headers, acc)
    assert (created["interval"], created["next_occurrence"]) == (2, "2027-03-15")
    rec_id = uuid.UUID(created["id"])

    # Projections (Upcoming and the dashboard read this route).
    r = await client.get(
        "/api/dashboard/projected-transactions?from=2027-01-01&to=2030-12-31", headers=auth_headers
    )
    assert r.status_code == 200, r.text
    assert [p["date"] for p in r.json() if p["recurring_id"] == str(rec_id)] == [d.isoformat() for d in EXPECTED]

    # Calendar: March of 2027 and 2029 show it, March 2028 does not.
    for month, shown in ((date(2027, 3, 1), True), (date(2028, 3, 1), False), (date(2029, 3, 1), True)):
        cal = await transaction_calendar_service.get_transaction_calendar(session, test_workspace.id, test_user.id, month=month)
        found = [item for day in cal.days for item in day.items if LICENCE in (getattr(item, "description", "") or "")]
        assert bool(found) is shown, month

    # Recurring month summary.
    for month, expected in ((date(2027, 3, 1), Decimal("300.00")), (date(2028, 3, 1), Decimal("0")), (date(2029, 3, 1), Decimal("300.00"))):
        summary = await service.get_month_summary(session, test_workspace.id, month, acc.currency)
        assert summary.expenses == expected, month

    # Predictive forecast through 2030.
    session.expunge_all()
    forecast = await generate_cashflow_forecast(
        session, test_workspace.id, horizon_days=(date(2030, 12, 31) - today).days, include_discretionary_burn=False
    )
    days = [p.date for p in forecast.daily_trajectory for e in p.events if LICENCE in e]
    assert days == EXPECTED

    # Occurrences list (F-005) and generation.
    rec = await session.get(RecurringTransaction, rec_id)
    listed = await recurring_lifecycle.list_occurrences(session, rec, date(2027, 1, 1), date(2031, 1, 1), today)
    assert [item.nominal_date for item in listed] == EXPECTED
    written = await service.generate_pending(session, test_user.id, up_to=date(2030, 12, 31), workspace_id=test_workspace.id)
    assert written == 2
    assert [row.date for row in await linked_rows(session, rec_id)] == EXPECTED


@pytest.mark.asyncio
async def test_rest_bounds_and_existing_rules(client, auth_headers, session, test_user, test_workspace, today):
    acc = await account(session, test_user, test_workspace, "Checking")
    await session.commit()
    for bad in (0, 25):
        r = await client.post(
            "/api/recurring-transactions",
            json={"description": LICENCE, "amount": "300.00", "currency": acc.currency, "type": "debit",
                  "frequency": "yearly", "interval": bad, "start_date": "2027-03-15", "account_id": str(acc.id)},
            headers=auth_headers,
        )
        assert r.status_code == 422, (bad, r.text)
    plain = await _create(client, auth_headers, acc, description="Synthetic Gym", frequency="monthly",
                          day_of_month=5, start_date="2027-01-05", interval=None)
    assert plain["interval"] == 1  # an omitted interval is every period
    r = await client.patch(f"/api/recurring-transactions/{plain['id']}", json={"interval": None}, headers=auth_headers)
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_rest_update_moves_the_pointer(client, auth_headers, session, test_user, test_workspace, today):
    acc = await account(session, test_user, test_workspace, "Checking")
    await session.commit()
    created = await _create(client, auth_headers, acc, interval=1, start_date="2026-03-15")
    await service.generate_pending(session, test_user.id, up_to=today, workspace_id=test_workspace.id)
    # 2026-03-15 was generated; the pointer is 2027-03-15. Every three years from the same start: 2029-03-15.
    r = await client.patch(f"/api/recurring-transactions/{created['id']}", json={"interval": 3}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert (r.json()["interval"], r.json()["next_occurrence"]) == (3, "2029-03-15")


@pytest.mark.asyncio
@pytest.mark.parametrize("transfer", [False, True], ids=["plain", "transfer"])
async def test_mcp_create_and_update(session, ext_ctx, test_user, test_workspace, today, transfer):
    acc = await account(session, test_user, test_workspace, f"Checking {uuid.uuid4().hex[:6]}")
    savings = await account(session, test_user, test_workspace, f"Savings {uuid.uuid4().hex[:6]}", type_="savings")
    await session.commit()
    if transfer:
        create = REGISTRY["propose_create_recurring_transfer"].handler
        args = {"from_account_id": str(acc.id), "to_account_id": str(savings.id)}
        update = REGISTRY["propose_update_recurring_transfer"].handler
    else:
        create = REGISTRY["propose_create_recurring_transaction"].handler
        args = {"account_id": str(acc.id), "type": "debit"}
        update = REGISTRY["propose_update_recurring_transaction"].handler
    base = {"description": LICENCE, "amount": 300, "frequency": "yearly", "start_date": "2027-03-15", **args}
    assert (await create(session=session, ctx=ext_ctx, interval=0, **base)) == {"error": "interval must be between 1 and 24"}
    preview = await create(session=session, ctx=ext_ctx, interval=2, **base)
    assert preview["proposed"]["interval"] == 2
    applied = await create(session=session, ctx=ext_ctx, interval=2, apply=True, **base)
    assert applied.get("applied") is True, applied
    rec = await session.get(RecurringTransaction, uuid.UUID(applied["id"]))
    assert (rec.interval, rec.next_occurrence) == (2, date(2027, 3, 15))
    changed = await update(session=session, ctx=ext_ctx, recurring_id=applied["id"], interval=3, apply=True)
    assert changed["target"]["interval"] == 2 and changed["changes"]["interval"] == 3 and changed.get("applied") is True
    session.expire_all()
    rec = await session.get(RecurringTransaction, uuid.UUID(applied["id"]))
    assert rec.interval == 3
    listed = await REGISTRY["list_recurring_transactions"].handler(session=session, ctx=ext_ctx)
    rows = listed["items"] if isinstance(listed, dict) else listed
    assert any(row["id"] == applied["id"] and row["interval"] == 3 for row in rows)


@pytest.mark.asyncio
async def test_change_from_a_date_carries_and_changes_the_interval(session, test_user, test_workspace, today):
    acc = await account(session, test_user, test_workspace, "Checking")
    rec = RecurringTransaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=acc.id,
        description=LICENCE, amount=Decimal("300.00"), currency=acc.currency, type="debit", frequency="yearly",
        interval=2, weekend_adjustment="none", day_of_month=15, start_date=date(2027, 3, 15), is_active=True,
        auto_generate=True, next_occurrence=date(2027, 3, 15),
    )
    session.add(rec)
    await session.commit()
    # A new price from 2028 on: the successor keeps every-two-years and starts on the next occurrence, 2029.
    result = await series.change_from(
        session, test_workspace.id, rec.id, date(2028, 1, 1),
        RecurringTransactionUpdate.model_validate({"amount": "320.00"}), preview=False,
    )
    assert result.schedule is not None
    assert (result.schedule.interval, result.schedule.start_date) == (2, date(2029, 3, 15))
    # From 2030 on, every year at 340.00: a change of interval starts on the rule's next date.
    again = await series.change_from(
        session, test_workspace.id, result.schedule.id, date(2030, 1, 1),
        RecurringTransactionUpdate.model_validate({"amount": "340.00", "interval": 1}), preview=False,
    )
    assert again.schedule is not None
    assert (again.schedule.interval, again.schedule.start_date) == (1, date(2030, 3, 15))


async def _every(session, test_user, test_workspace, interval, pointer):
    acc = await account(session, test_user, test_workspace, f"Checking {uuid.uuid4().hex[:6]}")
    rec = RecurringTransaction(
        id=uuid.uuid4(), user_id=test_user.id, workspace_id=test_workspace.id, account_id=acc.id,
        description=LICENCE, amount=Decimal("300.00"), currency=acc.currency, type="debit", frequency="yearly",
        interval=interval, weekend_adjustment="none", day_of_month=15, start_date=date(2024, 3, 15),
        is_active=True, auto_generate=True, next_occurrence=pointer,
    )
    session.add(rec)
    await session.commit()
    return rec


@pytest.mark.asyncio
async def test_a_smaller_interval_from_a_date_keeps_its_first_dates(session, test_user, test_workspace, monkeypatch):
    # Every 3 years from 2024-03-15 (2024 done), every year from 2025-06-01: 2026-03-15 is still to come.
    pin_today(monkeypatch, date(2025, 6, 1))
    rec = await _every(session, test_user, test_workspace, 3, date(2027, 3, 15))
    result = await series.change_from(
        session, test_workspace.id, rec.id, date(2025, 6, 1),
        RecurringTransactionUpdate.model_validate({"interval": 1}), preview=False,
    )
    assert result.schedule is not None
    assert (result.schedule.start_date, result.schedule.next_occurrence) == (date(2026, 3, 15), date(2026, 3, 15))


@pytest.mark.asyncio
async def test_another_interval_from_a_date_counts_from_the_series_start(session, test_user, test_workspace, monkeypatch):
    # Every 2 years from 2024, every 3 from mid-2024: 2027, 2030 (the 2024 rhythm, never 2025 or 2028).
    pin_today(monkeypatch, date(2024, 6, 1))
    rec = await _every(session, test_user, test_workspace, 2, date(2026, 3, 15))
    result = await series.change_from(
        session, test_workspace.id, rec.id, date(2024, 6, 1),
        RecurringTransactionUpdate.model_validate({"interval": 3}), preview=False,
    )
    assert result.schedule is not None
    assert (result.schedule.start_date, result.schedule.next_occurrence) == (date(2027, 3, 15), date(2027, 3, 15))


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["whole_series", "patch"])
async def test_a_smaller_interval_for_the_whole_series_keeps_its_first_dates(
    client, auth_headers, session, test_user, test_workspace, monkeypatch, route
):
    pin_today(monkeypatch, date(2025, 6, 1))
    rec = await _every(session, test_user, test_workspace, 3, date(2027, 3, 15))
    if route == "whole_series":
        fixed, _ = await series.correct_whole_series(
            session, test_workspace.id, rec.id, RecurringTransactionUpdate.model_validate({"interval": 1})
        )
        pointer = fixed.next_occurrence
    else:
        r = await client.patch(f"/api/recurring-transactions/{rec.id}", json={"interval": 1}, headers=auth_headers)
        assert r.status_code == 200, r.text
        pointer = date.fromisoformat(r.json()["next_occurrence"])
    assert pointer == date(2026, 3, 15)


@pytest.mark.asyncio
async def test_a_smaller_interval_never_lists_a_recorded_date_again(
    client, auth_headers, session, test_user, test_workspace, monkeypatch
):
    # A date the lower floor reaches again (2026-03-15, skipped while the rule ran every 2 years) is passed.
    pin_today(monkeypatch, date(2025, 6, 1))
    rec = await _every(session, test_user, test_workspace, 1, date(2025, 3, 15))
    r = await client.patch(f"/api/recurring-transactions/{rec.id}", json={"interval": 2}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["next_occurrence"] == "2026-03-15"
    await recurring_lifecycle.skip(session, test_workspace.id, rec.id, date(2026, 3, 15))
    r = await client.patch(f"/api/recurring-transactions/{rec.id}", json={"interval": 1}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["next_occurrence"] == "2027-03-15"  # 2025-03-15 is past; 2026-03-15 skipped


@pytest.mark.asyncio
async def test_the_occurrences_list_reaches_the_next_one(client, auth_headers, session, test_user, test_workspace, monkeypatch):
    # Every 2 years from 2024 seen on 2026-06-01: the next one, 2028-03-15, is beyond a year ahead.
    pin_today(monkeypatch, date(2026, 6, 1))
    rec = await _every(session, test_user, test_workspace, 2, date(2028, 3, 15))
    r = await client.get(f"/api/recurring-transactions/{rec.id}/occurrences", headers=auth_headers)
    assert r.status_code == 200, r.text
    assert "2028-03-15" in [o["nominal_date"] for o in r.json()]
    ctx = CallContext(user_id=test_user.id, conversation_id=uuid.uuid4(), external=True)
    listed = await REGISTRY["list_recurring_occurrences"].handler(session=session, ctx=ctx, recurring_id=str(rec.id))
    assert "2028-03-15" in [o["nominal_date"] for o in listed["items"]]


async def _paid_early(session, test_user, test_workspace):
    """Every 3 years from 2024; the 2027-03-15 charge came from the bank on 2027-03-08 and matched early
    (upstream moves the pointer to 2030 and writes no occurrence row)."""
    from app.models.transaction import Transaction
    from app.services import recurring_match_service

    rec = await _every(session, test_user, test_workspace, 3, date(2027, 3, 15))
    session.add(Transaction(
        user_id=test_user.id, workspace_id=test_workspace.id, account_id=rec.account_id, description="SYNTHETIC LICENCE",
        amount=Decimal("300.00"), currency=rec.currency, date=date(2027, 3, 8), type="debit", source="csv",
        status="posted", recurring_transaction_id=rec.id,
    ))
    recurring_match_service.advance_past(rec, date(2027, 3, 8))
    assert rec.next_occurrence == date(2030, 3, 15)
    await session.commit()
    return rec


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["patch", "whole_series_day", "change_from"])
async def test_a_date_paid_early_is_never_due_again(
    client, auth_headers, session, test_user, test_workspace, monkeypatch, route
):
    pin_today(monkeypatch, date(2027, 3, 10))
    rec = await _paid_early(session, test_user, test_workspace)
    if route == "patch":
        r = await client.patch(f"/api/recurring-transactions/{rec.id}", json={"interval": 1}, headers=auth_headers)
        assert r.status_code == 200, r.text
        assert r.json()["next_occurrence"] == "2028-03-15"
        written = await service.generate_pending(session, test_user.id, up_to=date(2027, 3, 15), workspace_id=test_workspace.id)
        assert written == 0
    elif route == "whole_series_day":
        fixed, _ = await series.correct_whole_series(
            session, test_workspace.id, rec.id, RecurringTransactionUpdate.model_validate({"day_of_month": 20})
        )
        assert fixed.next_occurrence == date(2030, 3, 20)
    else:
        result = await series.change_from(
            session, test_workspace.id, rec.id, date(2026, 1, 1),
            RecurringTransactionUpdate.model_validate({"interval": 1}), preview=False,
        )
        assert result.schedule is not None
        assert result.schedule.next_occurrence == date(2028, 3, 15)


@pytest.mark.asyncio
async def test_mcp_monthly_every_three_months_needs_its_day(session, ext_ctx, test_user, test_workspace, today):
    # The combined E2E run sent a monthly rule without day_of_month: the tool refuses it, as REST does.
    acc = await account(session, test_user, test_workspace, f"Checking {uuid.uuid4().hex[:6]}")
    await session.commit()
    create = REGISTRY["propose_create_recurring_transaction"].handler
    args = {"description": "Synthetic Review 88", "amount": 45, "type": "debit", "account_id": str(acc.id),
            "frequency": "monthly", "interval": 3, "start_date": "2027-01-10"}
    refused = await create(session=session, ctx=ext_ctx, **args)
    assert "proposed" not in refused and "day_of_month" in refused["error"]
    preview = await create(session=session, ctx=ext_ctx, day_of_month=10, **args)
    assert (preview["proposed"]["interval"], preview["proposed"]["day_of_month"]) == (3, 10)
