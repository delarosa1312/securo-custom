// Fork #98: each control-center widget keeps its own account selection (#96).
export const DASHBOARD_VIEW_IDS = {
  accountBalances: 'dashboard:account-balances',
  payables: 'dashboard:payables',
  receivables: 'dashboard:receivables',
  cashFlow: 'dashboard:cash-flow',
  results: 'dashboard:results',
  categories: 'dashboard:categories',
} as const
