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
    return all.filter((rt) => !continued.has(rt.id)).map((rt) => seriesView(rt, all))
  }, [all])
  const counts = useMemo(() => {
    const out: Record<StatusTab, number> = { active: 0, inactive: 0, deleted: 0 }
    for (const rt of shown) out[tabOf(rt)] += 1
    return out
  }, [shown])
  const rows = useMemo(() => shown.filter((rt) => tabOf(rt) === tab), [shown, tab])
  return { all, rows, counts, tab, setTab }
}

/** Every part of rt's series, oldest first (rt is its current part). */
export function seriesParts(rt: LifecycleRecurring, all: LifecycleRecurring[]): LifecycleRecurring[] {
  const parts = [rt]
  for (let steps = 0; parts[0].predecessor_id && steps < all.length; steps += 1) {
    const previous = all.find((other) => other.id === parts[0].predecessor_id)
    if (!previous) break
    parts.unshift(previous)
  }
  return parts
}

/** The first part's start of rt's series: End may fall before a change date (#70). */
export function seriesStart(rt: LifecycleRecurring, all: LifecycleRecurring[]): string {
  return seriesParts(rt, all)[0].start_date
}

const cancelled = (rt: LifecycleRecurring) => Boolean(rt.end_date && rt.end_date < rt.start_date)

/**
 * The list row of a split series (#70): it runs while any part runs, and its next occurrence is the
 * earliest one of a running part. After an End before a change date the current part never starts,
 * so the row shows the amount of the part that still runs. Actions still go to the current part.
 */
export function seriesView(rt: LifecycleRecurring, all: LifecycleRecurring[]): LifecycleRecurring {
  if (!rt.predecessor_id || rt.deleted_at) return rt
  const parts = seriesParts(rt, all)
  const running = parts.filter((part) => part.is_active)
  if (running.length === 0) return rt
  const next = running.map((part) => part.next_occurrence).sort()[0]
  const view = { ...rt, is_active: true, next_occurrence: next }
  if (!cancelled(rt)) return view
  const last = [...parts].reverse().find((part) => !cancelled(part)) ?? rt
  return { ...view, amount: last.amount, amount_primary: last.amount_primary, fx_rate_used: last.fx_rate_used }
}
