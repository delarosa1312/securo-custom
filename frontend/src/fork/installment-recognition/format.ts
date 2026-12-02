import type { AxiosError } from 'axios'

/** "Oct 2025": when the last parcel is expected. */
export function showMonth(iso: string, dateLocale: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(dateLocale, { month: 'short', year: 'numeric' })
}

/** 409: the rows changed since the preview (or repeat a parcel already in Securo); 404: nothing to undo. */
export function refusalStatus(error: unknown): number | undefined {
  return (error as AxiosError | null)?.response?.status
}
