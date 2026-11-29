import type { TFunction } from 'i18next'

import { api } from '@/lib/api'
import type { ProposalData } from '@/lib/agent-proposals'

import type { TransactionDeleteKind } from './kinds'
import type { DeletionPreview } from './types'

// Fork #33: the in-app cards for propose_delete_transaction and propose_cancel_installments.

export { isTransactionDeleteKind } from './kinds'

type Fmt = (amount: unknown, currency: unknown) => string

const KEY = 'fork.transactionDelete.proposal'

export function transactionDeleteTitle(kind: TransactionDeleteKind, t: TFunction): string {
  return t(`${KEY}.${kind}`)
}

export function transactionDeleteSummary(
  kind: TransactionDeleteKind,
  data: ProposalData,
  t: TFunction,
  fmt: Fmt,
): string {
  const d = data as unknown as DeletionPreview
  const rows = d.deleted ?? []
  const first = rows[0]
  if (!first) return ''
  const after = d.series_after?.[0]
  const left = after ? t(`${KEY}.left`, { count: after.parcels, total: fmt(after.total, first.currency) }) : ''
  const names = { description: first.description, account: first.account ?? '?' }
  if (kind === 'cancel_installments') {
    return t(`${KEY}.cancel`, { ...names, count: rows.length, amount: fmt(d.amount_cancelled, first.currency) }) + left
  }
  const otherLeg = rows[1] ? t(`${KEY}.otherLeg`, { account: rows[1].account ?? '?' }) : ''
  return t(`${KEY}.delete`, { ...names, amount: fmt(first.amount, first.currency) }) + otherLeg + left
}

// Only the routes the two tools preview, for one transaction; the cancellation sends the parcels it listed, so a
// parcel that changed since the preview is refused instead of skipped.
const ROUTES: Record<TransactionDeleteKind, RegExp> = {
  delete_transaction: /^DELETE \/api(\/transactions\/[0-9a-f-]{36})$/,
  cancel_installments: /^POST \/api(\/transactions\/[0-9a-f-]{36}\/cancel-installments)$/,
}

export async function applyTransactionDelete(kind: TransactionDeleteKind, data: ProposalData): Promise<string> {
  const d = data as unknown as DeletionPreview
  const match = ROUTES[kind].exec(String(d.apply_endpoint ?? ''))
  if (!match) throw new Error('This proposal has no apply route')
  const url = match[1]
  if (kind === 'delete_transaction') {
    await api.request({ method: 'DELETE', url, params: { apply_to: 'this' } })
  } else {
    const ids = d.apply_body?.transaction_ids
    if (!ids?.length) throw new Error('This proposal lists no parcel to cancel')
    await api.request({ method: 'POST', url, data: { transaction_ids: ids } })
  }
  return url.split('/')[2]
}
