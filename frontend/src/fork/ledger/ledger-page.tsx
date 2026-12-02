import { useMemo } from 'react'

import { monthRange } from '@/lib/month-utils'

import type { PageHandlers } from './use-ledger-actions'
import { LedgerScreen } from './ledger-view'
import type { LedgerParams } from './types'

const TYPES = new Set(['debit', 'credit', 'transfer'])
const STATUSES = new Set(['posted', 'pending'])

/**
 * The page's own state as the ledger's request: its range (the month on screen when the page shows all
 * history), its account filter and its visibility filters, which hide rows and never change a balance.
 */
export function LedgerView(props: {
  from: string
  to: string
  month: string
  accountIds: string[]
  q: string
  categoryIds: string[]
  tags: string[]
  payeeId: string
  type: string
  status: string
  minAmount: string
  maxAmount: string
  canWrite: boolean
  page: PageHandlers
}) {
  const { from, to, month, q, categoryIds, tags, payeeId, type, status, minAmount, maxAmount } = props
  const range = from && to ? { from, to } : monthRange(month)
  const filters = useMemo(() => {
    const amount = (value: string) => (value.trim() === '' || Number.isNaN(Number(value)) ? undefined : Number(value))
    return {
      q: q || undefined,
      category_ids: categoryIds.length ? categoryIds : undefined,
      tags: tags.length ? tags : undefined,
      payee_id: payeeId || undefined,
      type: TYPES.has(type) ? (type as LedgerParams['type']) : undefined,
      status: STATUSES.has(status) ? (status as LedgerParams['status']) : undefined,
      min_amount: amount(minAmount),
      max_amount: amount(maxAmount),
    }
  }, [q, categoryIds, tags, payeeId, type, status, minAmount, maxAmount])
  return (
    <LedgerScreen
      from={range.from}
      to={range.to}
      accountIds={props.accountIds}
      filters={filters}
      canWrite={props.canWrite}
      page={props.page}
    />
  )
}
