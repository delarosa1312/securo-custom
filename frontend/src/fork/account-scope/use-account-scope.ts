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

function persist(queryClient: QueryClient, workspaceId: string | null, onFail: () => void) {
  const key = ['ui-layouts', workspaceId]
  const chain = workspaceId ?? ''
  const send = () => {
    const items = queryClient.getQueryData<Layouts>(key)?.account_scopes ?? []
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
    // A view waits for this read; when it fails the view shows its default at once.
    retry: false,
  })
  const accounts = useQuery({ queryKey: ['accounts'], queryFn: () => accountsApi.list() })
  const accountList = useMemo(() => accounts.data ?? [], [accounts.data])

  const items = (layouts.data as Layouts | undefined)?.account_scopes ?? NO_ITEMS
  const stored = items.find((item) => item.id === viewId)?.scope ?? null
  const accountIds = useMemo(
    () => resolveScope(stored, defaultMode, accountList, activeAccountIds),
    [stored, defaultMode, accountList, activeAccountIds],
  )

  const save = useCallback(
    (scope: StoredScope | null) => {
      queryClient.setQueryData<Layouts>(layoutsKey, (old) => ({
        dashboard: null,
        reports: null,
        ...old,
        account_scopes: withViewScope(old?.account_scopes ?? [], viewId, scope),
      }))
      persist(queryClient, workspaceId, () => toast.error(t('fork.accountScope.saveFailed')))
    },
    [queryClient, layoutsKey, viewId, workspaceId, t],
  )

  const setAccountIds = useCallback((ids: string[]) => save({ mode: 'custom', account_ids: [...new Set(ids)] }), [save])
  const isNone = accountIds !== null && accountIds.length === 0

  return {
    viewId,
    accountIds,
    queryIds: accountIds && accountIds.length > 0 ? accountIds : undefined,
    isNone,
    queryKey: ['account-scope', viewId, accountIds],
    ready: !layouts.isPending && !accounts.isPending,
    mode: stored?.mode ?? defaultMode,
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
