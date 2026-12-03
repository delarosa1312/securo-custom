export type TransactionsView = 'list' | 'calendar' | 'ledger'

/** The Transactions page's `view` query parameter (fork #97 adds `ledger`). */
export function readTransactionsView(value: string | null): TransactionsView {
  return value === 'calendar' || value === 'ledger' ? value : 'list'
}
