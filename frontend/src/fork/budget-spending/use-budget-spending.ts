import { useQuery } from '@tanstack/react-query'

import { budgets as budgetsApi, dashboard } from '@/lib/api'

/**
 * #38 (F1, Q9): with every account, the Budgets page's spending per category is the budget comparison's projected
 * amount, which nets refunds and reimbursements like the budget-aware Cash Flow. A collection of accounts keeps
 * upstream's spending by category, since the comparison has no account filter.
 */
export function useBudgetSpending(month: string, monthParam: string, activeAccountIds: string[] | null) {
  const noAccounts = activeAccountIds !== null && activeAccountIds.length === 0
  const allAccounts = activeAccountIds === null
  const comparison = useQuery({
    queryKey: ['budgets', 'comparison', month],
    queryFn: () => budgetsApi.comparison(monthParam),
    enabled: allAccounts,
  })
  const spending = useQuery({
    queryKey: ['dashboard', 'spending', month, activeAccountIds],
    queryFn: () => dashboard.spendingByCategory(monthParam, activeAccountIds ?? undefined),
    enabled: !allAccounts && !noAccounts,
  })
  const active = allAccounts ? comparison : spending
  const rows: [string | null, number][] = noAccounts
    ? []
    : allAccounts
      ? (comparison.data ?? []).map((row) => [row.category_id, row.projected_amount])
      : (spending.data ?? []).map((item) => [item.category_id, item.projected_total])
  return {
    byCategory: new Map(rows),
    available: noAccounts || (!active.isPending && !active.isError),
    isError: !noAccounts && active.isError,
    refetch: active.refetch,
  }
}
