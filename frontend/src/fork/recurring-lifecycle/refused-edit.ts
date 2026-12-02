import { extractApiError } from '@/lib/api-errors'

/**
 * Fork #58: the reason a plain schedule's save was refused (422 with a sentence, such as a split series'
 * start date), instead of upstream's bare "Error". Other failures keep the fallback, as upstream shows them.
 */
export function refusedEditMessage(error: unknown, fallback: string): string {
  const response = (error as { response?: { status?: number; data?: { detail?: unknown } } } | null)?.response
  if (response?.status === 422 && typeof response.data?.detail === 'string') return extractApiError(error, fallback)
  return fallback
}
