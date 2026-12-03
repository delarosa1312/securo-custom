import { shouldShowPendingBadge } from '@/lib/transaction-status'

import type { LedgerRow } from './types'

export type LedgerAction =
  | 'confirm' | 'open' | 'installments' | 'refund' | 'counterpart' | 'delete'
  | 'record' | 'link' | 'skip' | 'unskip' | 'changeFrom' | 'end'

/** What a row's menu offers (L5). Rows that are not records yet act through their schedule. */
export function actionsFor(row: LedgerRow, canWrite: boolean): LedgerAction[] {
  if (row.kind === 'transaction') {
    const out: LedgerAction[] = []
    // A bank's own pending row follows the bank, as the list's post-today does.
    if (canWrite && row.transaction && shouldShowPendingBadge(row.transaction)) out.push('confirm')
    out.push((row.total_installments ?? 0) > 1 ? 'installments' : 'open')
    if (row.counterpart) out.push('counterpart')
    if (canWrite && row.type === 'debit' && !row.counterpart) out.push('refund')
    if (canWrite) out.push('delete')
    return out
  }
  if (row.kind !== 'occurrence' || !canWrite) return []
  if (row.state === 'skipped') return ['unskip']
  // #99: a provision is never recorded, linked or skipped; its series can still change or end.
  if (row.provision_used != null) return ['changeFrom', 'end']
  const transfer = row.counterpart !== null
  if (row.state === 'overdue_occurrence') return ['record', ...(transfer ? [] : ['link' as const]), 'skip', 'changeFrom', 'end']
  return ['record', 'skip', 'changeFrom', 'end']
}
