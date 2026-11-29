// Fork #53 (D-020): the in-app card creates through the fork route that refuses an exact repeat (409) unless the
// user confirmed a second identical transaction.
import { api, type transactions } from '@/lib/api'
import type { Transaction } from '@/types'

import type { RecordedRow } from './types'

type CreateBody = Parameters<typeof transactions.create>[0]

/** ``acknowledged``: the rows the card showed when the user chose "Add anyway"; one recorded since is refused again. */
export async function createChecked(body: CreateBody, acknowledged: string[]): Promise<Transaction> {
  const { data } = await api.post<Transaction>('/transactions/create-checked', body, {
    params: acknowledged.length ? { acknowledged } : undefined,
    paramsSerializer: { indexes: null },
  })
  return data
}

/** The rows the server found when it refused an exact repeat; null for any other error. */
export function alreadyRecordedIn(error: unknown): RecordedRow[] | null {
  const response = (error as { response?: { status?: number; data?: { detail?: unknown } } })?.response
  const detail = response?.data?.detail as { code?: string; already_recorded?: RecordedRow[] } | undefined
  return response?.status === 409 && detail?.code === 'already_recorded' ? (detail.already_recorded ?? []) : null
}
