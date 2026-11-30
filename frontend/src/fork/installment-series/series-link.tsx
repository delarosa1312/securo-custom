// Fork #26 (Q42): in a parcel's edit dialog, where it sits in its purchase and a link to every parcel.
import { useState } from 'react'
import { useTranslation } from 'react-i18next'

import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatCurrency } from '@/lib/format'
import type { Transaction } from '@/types'

import { InstallmentSeriesDialog } from './installment-series-dialog'

const KEY = 'fork.installmentSeries'

export function InstallmentSeriesLink({
  transaction,
  onOpenParcel,
}: {
  transaction: Transaction | null
  onOpenParcel?: (tx: Transaction) => void
}) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const [open, setOpen] = useState(false)
  if (!transaction || transaction.installment_number == null || transaction.total_installments == null) return null
  const total = transaction.installment_total_amount
  return (
    <p className="-mt-2 mb-3 text-sm text-muted-foreground">
      {t(`${KEY}.position`, { number: transaction.installment_number, count: transaction.total_installments })}
      {total != null && (
        <> · {t(`${KEY}.positionTotal`, { total: mask(formatCurrency(Number(total), transaction.currency, locale)) })}</>
      )}
      {' '}
      <button type="button" className="text-primary underline-offset-4 hover:underline" onClick={() => setOpen(true)}>
        {t(`${KEY}.seeAll`, { count: transaction.total_installments })}
      </button>
      <InstallmentSeriesDialog
        from={open ? transaction : null}
        onClose={() => setOpen(false)}
        onOpenParcel={
          onOpenParcel
            ? (row) => {
                setOpen(false)
                onOpenParcel(row)
              }
            : undefined
        }
      />
    </p>
  )
}
