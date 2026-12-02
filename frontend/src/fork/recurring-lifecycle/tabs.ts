import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'

import { recurringLifecycle } from './api'
import type { LifecycleRecurring } from './edit-scope'

export type StatusTab = 'active' | 'inactive' | 'deleted'

export function tabOf(rt: LifecycleRecurring): StatusTab {
  if (rt.deleted_at) return 'deleted'
  return rt.is_active ? 'active' : 'inactive'
}

/**
 * Fork F-005 (Q15): the page's own list (active and paused) plus the deleted schedules, split into
 * Active, Inactive and Deleted. A split series shows once, under its current part; `all` keeps the
 * earlier parts for the "since" line.
 */
export function useRecurringTabs(live: LifecycleRecurring[] | undefined) {
  const [tab, setTab] = useState<StatusTab>('active')
  const deleted = useQuery({
    queryKey: ['recurring', 'lifecycle', 'deleted'],
    queryFn: () => recurringLifecycle.list('deleted') as Promise<LifecycleRecurring[]>,
  })
  const all = useMemo(() => [...(live ?? []), ...(deleted.data ?? [])], [live, deleted.data])
  const shown = useMemo(() => {
    const continued = new Set(all.map((rt) => rt.predecessor_id).filter(Boolean))
    return all.filter((rt) => !continued.has(rt.id))
  }, [all])
  const counts = useMemo(() => {
    const out: Record<StatusTab, number> = { active: 0, inactive: 0, deleted: 0 }
    for (const rt of shown) out[tabOf(rt)] += 1
    return out
  }, [shown])
  const rows = useMemo(() => shown.filter((rt) => tabOf(rt) === tab), [shown, tab])
  return { all, rows, counts, tab, setTab }
}

/** The first part's start of rt's series: End may fall before a change date (#70). */
export function seriesStart(rt: LifecycleRecurring, all: LifecycleRecurring[]): string {
  let first = rt
  for (let steps = 0; first.predecessor_id && steps < all.length; steps += 1) {
    const previous = all.find((other) => other.id === first.predecessor_id)
    if (!previous) break
    first = previous
  }
  return first.start_date
}
