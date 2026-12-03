export type TransactionsView = 'list' | 'calendar' | 'ledger'

const KEY = 'securo.transactions.view'

/** The Transactions page's `view` query parameter (fork #97 adds `ledger`). */
export function readTransactionsView(value: string | null): TransactionsView {
  return value === 'calendar' || value === 'ledger' ? value : 'list'
}

/** Fork #118: the last mode chosen, device-local like the page size; the URL parameter still wins. */
export function storedTransactionsView(): TransactionsView {
  try {
    return readTransactionsView(localStorage.getItem(KEY))
  } catch {
    return 'list'
  }
}

export function storeTransactionsView(view: TransactionsView): void {
  try {
    localStorage.setItem(KEY, view)
  } catch {
    /* private mode: the mode is simply not remembered */
  }
}

/** The URL's mode when it names one, else the remembered mode. */
export function initialTransactionsView(param: string | null): TransactionsView {
  return param === null ? storedTransactionsView() : readTransactionsView(param)
}
