import api from '@/lib/api'

import type { PayOffBody, PayOffPreview } from './types'

/** Fork #27: preview, then apply with the preview's `apply_body`. */
export async function payOffInstallments(id: string, body: PayOffBody): Promise<PayOffPreview> {
  const { data } = await api.post<PayOffPreview>(`/transactions/${id}/pay-off`, body)
  return data
}
