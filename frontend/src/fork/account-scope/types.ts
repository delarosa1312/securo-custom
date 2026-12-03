// Fork #96: which accounts one view shows. See the interface on issue #96.

export type ScopeMode = 'all' | 'available' | 'custom'
export type ScopeDefault = 'all' | 'available'

/** As saved for a view: `custom` lists its accounts ([] is none); the other two follow the accounts. */
export interface StoredScope {
  mode: ScopeMode
  account_ids?: string[]
}

/** One saved view in the `account_scopes` layout surface. */
export interface ViewScopeItem {
  id: string
  scope: StoredScope
}

export interface AccountScope {
  viewId: string
  /** null = all accounts (or the active Collection's); [] = none. */
  accountIds: string[] | null
  /** What to pass to API helpers: undefined for all, never [] (the client would read it as all). */
  queryIds: string[] | undefined
  /** Nothing selected: the caller fetches nothing and shows `AccountScopeEmpty`. */
  isNone: boolean
  queryKey: readonly unknown[]
  /** Saved selection and (when needed) accounts known; until then fetch nothing and show loading. */
  ready: boolean
  /** The saved list was read, so a change can be saved. */
  canSave: boolean
  mode: ScopeMode
  defaultMode: ScopeDefault
  isDefault: boolean
  setAccountIds: (ids: string[]) => void
  toggle: (accountId: string) => void
  selectAll: () => void
  selectAvailable: () => void
  selectNone: () => void
  applyCollection: (collectionId: string) => void
  reset: () => void
}

/** The views wired in #96; other lanes add their own ids. */
export const VIEW_IDS = {
  balanceFlow: 'dashboard:balance-flow',
  spendingByCategory: 'dashboard:spending-by-category',
  transactions: 'transactions',
  reportsCashFlow: 'reports:cash-flow', // #118
} as const

/** The layout surface that holds every view's selection. */
export const ACCOUNT_SCOPES_SURFACE = 'account_scopes'
