import { useCallback, useContext, useMemo } from 'react'
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { accounts as accountsApi, api, uiLayouts, type UiLayouts } from '@/lib/api'
import { WorkspaceContext } from '@/contexts/workspace-context'
import { useCollectionFilter } from '@/contexts/collection-filter-context'
import { resolveScope, toggled, withViewScope } from './resolve'
import {
  ACCOUNT_SCOPES_SURFACE,
  type AccountScope,
  type ScopeDefault,
  type StoredScope,
  type ViewScopeItem,
} from './types'

type Layouts = UiLayouts & { account_scopes?: ViewScopeItem[] | null }

const NO_ITEMS: ViewScopeItem[] = []
// Per workspace: saves go out one after another, each sending the latest list, so the server ends on the last choice.
const writeChains = new Map<string, Promise<unknown>>()

function workspaceHeader(workspaceId: string | null) {
  return workspaceId ? { headers: { 'X-Workspace-Id': workspaceId } } : undefined
}

// Each save carries the list it was made from, so one that goes out late (queued, or after a workspace
// switch emptied the cache) still sends that workspace's choices, never an empty list by accident.
function persist(queryClient: QueryClient, workspaceId: string | null, items: ViewScopeItem[], onFail: () => void) {
  const key = ['ui-layouts', workspaceId]
  const chain = workspaceId ?? ''
  const send = () => {
    const url = `/ui/layouts/${ACCOUNT_SCOPES_SURFACE}`
    return items.length > 0
      ? api.put(url, { items }, workspaceHeader(workspaceId))
      : api.delete(url, workspaceHeader(workspaceId))
  }
  const queued = (writeChains.get(chain) ?? Promise.resolve()).catch(() => {}).then(send)
  writeChains.set(chain, queued)
  queued.catch(() => {
    onFail()
    queryClient.invalidateQueries({ queryKey: key })
  })
}

/**
 * Fork #96: the accounts one view shows, chosen in that view and kept with the
 * person's layouts. Changing it never touches the available-balance setting or
 * any Collection.
 */
export function useAccountScope(viewId: string, options: { default?: ScopeDefault } = {}): AccountScope {
  const defaultMode = options.default ?? 'all'
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const workspaceId = useContext(WorkspaceContext)?.current?.id ?? null
  const { activeAccountIds, collections } = useCollectionFilter()

  const layoutsKey = useMemo(() => ['ui-layouts', workspaceId], [workspaceId])
  // Same query as useLayout, so the dashboard reads its layouts once.
  const layouts = useQuery({
    queryKey: layoutsKey,
    queryFn: () => uiLayouts.get(workspaceId),
    staleTime: Infinity,
    retry: 1,
    // A view waits for this read before it fetches; a failure shows its default (and allows no saving) soon.
    retryDelay: 250,
  })
  const accounts = useQuery({ queryKey: ['accounts'], queryFn: () => accountsApi.list() })
  const accountList = useMemo(() => accounts.data ?? [], [accounts.data])

  const items = (layouts.data as Layouts | undefined)?.account_scopes ?? NO_ITEMS
  const stored = items.find((item) => item.id === viewId)?.scope ?? null
  const accountIds = useMemo(
    () => resolveScope(stored, defaultMode, accountList, activeAccountIds),
    [stored, defaultMode, accountList, activeAccountIds],
  )

  // Only once the saved list is known: a save sends the whole list, so saving over a failed read would drop the
  // other views' choices.
  const canSave = layouts.isSuccess
  const save = useCallback(
    (wanted: StoredScope | null) => {
      if (!canSave) return
      // The view's own default is "nothing saved", so it never shows as a choice to reset.
      const scope = wanted && wanted.mode === defaultMode ? null : wanted
      const current = queryClient.getQueryData<Layouts>(layoutsKey)
      const next = withViewScope(current?.account_scopes ?? [], viewId, scope)
      void queryClient.cancelQueries({ queryKey: layoutsKey })
      queryClient.setQueryData<Layouts>(layoutsKey, (old) => ({ dashboard: null, reports: null, ...old, account_scopes: next }))
      persist(queryClient, workspaceId, next, () => toast.error(t('fork.accountScope.saveFailed')))
    },
    [canSave, defaultMode, queryClient, layoutsKey, viewId, workspaceId, t],
  )

  const setAccountIds = useCallback((ids: string[]) => save({ mode: 'custom', account_ids: [...new Set(ids)] }), [save])
  const mode = stored?.mode ?? defaultMode
  // `all` needs no account list; the other two are checked against it.
  const ready = !layouts.isPending && (mode === 'all' || !accounts.isPending)
  const isNone = ready && accountIds !== null && accountIds.length === 0

  return {
    viewId,
    accountIds,
    queryIds: accountIds && accountIds.length > 0 ? accountIds : undefined,
    isNone,
    queryKey: ['account-scope', viewId, accountIds],
    ready,
    canSave,
    mode,
    defaultMode,
    isDefault: stored === null,
    setAccountIds,
    toggle: (accountId) => setAccountIds(toggled(accountIds, accountList, accountId)),
    selectAll: () => save({ mode: 'all' }),
    selectAvailable: () => save({ mode: 'available' }),
    selectNone: () => setAccountIds([]),
    applyCollection: (collectionId) => {
      const collection = collections.find((c) => c.id === collectionId)
      if (collection) setAccountIds(collection.account_ids)
    },
    reset: () => save(null),
  }
}
