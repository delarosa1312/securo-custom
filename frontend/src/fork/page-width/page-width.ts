// #145: whether a page uses the whole window width or the classic 1280 px box, per page and per user. Stored in the
// free-form `user.preferences` under `page_width` ({ pageKey: boolean }); a missing key means the page's default.
export const PAGE_WIDTH_PREFERENCE_KEY = 'page_width'

/** Pages that start full width: the ones built from wide tables, charts and cards. Everything else starts boxed. */
const WIDE_BY_DEFAULT = new Set(['dashboard', 'transactions', 'reports', 'budgets', 'account-detail'])

/** The remembered key of a page: its first path segment, with the account detail page apart from the list. */
export function pageKey(pathname: string): string {
  const parts = pathname.split('/').filter(Boolean)
  if (parts.length === 0) return 'dashboard'
  if (parts[0] === 'accounts' && parts.length > 1) return 'account-detail'
  return parts[0]
}

export function defaultFullWidth(key: string): boolean {
  return WIDE_BY_DEFAULT.has(key)
}

export function readFullWidth(preferences: Record<string, unknown> | null | undefined, key: string): boolean {
  const stored = preferences?.[PAGE_WIDTH_PREFERENCE_KEY]
  const value = stored && typeof stored === 'object' ? (stored as Record<string, unknown>)[key] : undefined
  return typeof value === 'boolean' ? value : defaultFullWidth(key)
}

/** Full width removes the box; the horizontal padding stays so content never touches the window edge. */
export function widthClass(fullWidth: boolean): string {
  return fullWidth ? 'max-w-none' : 'max-w-7xl'
}
