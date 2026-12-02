import type { AxiosError } from 'axios'

/** "Oct 2025": when the last parcel is expected. */
export function showMonth(iso: string, dateLocale: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(dateLocale, { month: 'short', year: 'numeric' })
}

/** The server's refusal code: changed, duplicate, not_recognized or not_combinable; undefined for any other failure. */
export function refusalCode(error: unknown): string | undefined {
  const detail = (error as AxiosError<{ detail?: { code?: string } }> | null)?.response?.data?.detail
  return typeof detail === 'object' && detail ? detail.code : undefined
}

/** "3 to 5" for consecutive parcels, "3, 5 and 6" otherwise. */
export function parcelRange(numbers: number[], t: (key: string, options?: Record<string, unknown>) => string, locale: string): string {
  if (numbers.length === 1) return String(numbers[0])
  const consecutive = numbers.every((n, i) => i === 0 || n === numbers[i - 1] + 1)
  if (consecutive) return t('fork.installmentRecognition.range', { from: numbers[0], to: numbers[numbers.length - 1] })
  return new Intl.ListFormat(locale, { type: 'conjunction' }).format(numbers.map(String))
}
