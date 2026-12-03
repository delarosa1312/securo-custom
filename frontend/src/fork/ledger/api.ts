import api from '@/lib/api'
import type { Transaction } from '@/types'

import type { LedgerOptions, LedgerParams, LedgerResponse, LedgerState } from './types'

export const ledgerApi = {
  get: async (params: LedgerParams): Promise<LedgerResponse> => {
    const { data } = await api.get('/transactions/ledger', { params, paramsSerializer: { indexes: null } })
    return data
  },
  /**
   * "Confirm" (D-036): the row becomes posted on the day it was paid; the amount and the rest stay. The update
   * moves a transfer's other leg to the same day but not its status, so that leg is posted too, as post-today does.
   */
  confirm: async (id: string, paidOn: string, pairId?: string | null): Promise<Transaction> => {
    const { data } = await api.patch(`/transactions/${id}`, { status: 'posted', date: paidOn })
    if (pairId) await api.patch(`/transactions/${pairId}`, { status: 'posted' })
    return data
  },
}

const SHOW_STATES: Record<Exclude<LedgerOptions['show'], 'all'>, LedgerState[]> = {
  confirmed: ['confirmed'],
  pending: ['pending_future', 'pending_overdue'],
  projected: ['projected_recurring', 'invoice_expected'],
  overdue: ['pending_overdue', 'overdue_occurrence'],
}

/** The ledger's own filters as query parameters; they hide rows, never change a balance. */
export function optionParams(options: LedgerOptions): Partial<LedgerParams> {
  return {
    states: options.show === 'all' ? undefined : SHOW_STATES[options.show],
    recurring: options.recurring ?? undefined,
    installments: options.installments ?? undefined,
    transfers: options.transfers ? [options.transfers] : undefined,
  }
}
