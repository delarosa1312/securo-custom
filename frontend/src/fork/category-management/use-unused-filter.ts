import { useCallback, useState } from 'react'

import { useUnusedCategories } from './api'

/** Fork #122: the Categories page's "Unused" filter. Off by default: every category stays listed. */
export function useUnusedFilter() {
  const [unusedOnly, setUnusedOnly] = useState(false)
  const unused = useUnusedCategories(unusedOnly)
  const unusedIds = new Set((unused.data ?? []).map((item) => item.id))
  const isVisible = useCallback(
    (category: { id: string }) => !unusedOnly || unusedIds.has(category.id),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [unusedOnly, unused.data],
  )
  return { unusedOnly, setUnusedOnly, isVisible, loading: unusedOnly && unused.isLoading, count: unusedIds.size }
}
