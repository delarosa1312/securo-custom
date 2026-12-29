"""Auto-imports all tool modules so they register themselves into the
shared registry on startup.
"""
from mcp_server.tools import (  # noqa: F401
    transactions,
    accounts,
    categories,
    payees,
    budgets,
    reports,
    search,
    aggregate,
    proposals,
    asset_proposals,
    knowledge,
    lifecycle,
    groups,
    forecast,
    rules,
    transfers,
    routines,
    fork_accounts,  # fork F-001
    fork_recurring_transfers,  # fork F-004
    fork_recurring_lifecycle,  # fork F-005
    fork_forecast_settings,  # fork F-003
    fork_transaction_delete,  # fork #33
    fork_category_management,  # fork #122
    fork_installment_recognition,  # fork #28
    fork_installment_settlement,  # fork #121
    fork_installments,  # fork #26
    fork_installment_payoff,  # fork #27
    fork_transfers,  # fork #87
    fork_ledger,  # fork #97
    fork_dashboard,  # fork #98
)
