// Fork #26 (Q42): the n/N badge of a parcel opens the list of its purchase. Same look as the badge it replaces.
import { useState } from 'react'
import { useTranslation } from 'react-i18next'

import { cn } from '@/lib/utils'
import type { Transaction } from '@/types'

import { InstallmentSeriesDialog } from './installment-series-dialog'

type Parcel = Pick<
  Transaction,
  'id' | 'description' | 'currency' | 'installment_number' | 'total_installments'
>

export function InstallmentBadge({
  tx,
  className,
  title,
  onOpenParcel,
}: {
  tx: Parcel
  className?: string
  title?: string
  onOpenParcel?: (tx: Transaction) => void
}) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  if (tx.installment_number == null || tx.total_installments == null) return null
  return (
    <>
      <button
        type="button"
        className={cn(className, 'cursor-pointer hover:brightness-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring')}
        title={title}
        aria-label={t('fork.installmentSeries.open', { count: tx.total_installments })}
        onClick={(event) => {
          // The badge sits on a clickable row: open the list, not the row.
          event.stopPropagation()
          setOpen(true)
        }}
      >
        {tx.installment_number}/{tx.total_installments}
      </button>
      {open && (
        <span onClick={(event) => event.stopPropagation()} className="contents">
          <InstallmentSeriesDialog
            from={tx}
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
        </span>
      )}
    </>
  )
}
