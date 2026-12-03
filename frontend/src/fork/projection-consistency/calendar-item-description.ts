// F-006 (#8, Q13): the calendar lists an open invoice it counts as "Invoice <number> (expected)".
// The server sends that in English; the web app shows it in the user's language.
// #95 (Q52): a schedule occurrence dated today or earlier that is not a row is listed on its due date and
// counted from tomorrow, so the row says so.
import type { TFunction } from 'i18next'

import { provisionDescription } from '@/fork/recurring-provision/projected-description'
import { showDate } from '@/fork/recurring-lifecycle/format'
import type { TransactionCalendarItem } from '@/types'

export function calendarItemDescription(item: TransactionCalendarItem, t: TFunction, dateLocale = 'en-US'): string {
  if (item.source === 'recurring' && item.provision_used != null) {
    return provisionDescription(item.description, item.provision_used, t, dateLocale)
  }
  if (item.source === 'recurring' && item.status === 'overdue') {
    return t('fork.projections.overdueSince', { description: item.description, date: showDate(item.date, dateLocale) })
  }
  if (item.source !== 'invoice') return item.description
  return item.invoice_number
    ? t('fork.projections.invoiceExpected', { number: item.invoice_number })
    : t('fork.projections.invoiceExpectedNoNumber')
}
