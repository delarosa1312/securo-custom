// Fork #27 (Q43): "Pay off remaining" in the footer of a pending parcel's edit dialog. The page draws the button.
import { type ReactNode, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { useEffectiveTimezone } from '@/hooks/use-timezone'
import { todayInTimezone } from '@/lib/date-utils'
import type { Transaction } from '@/types'

import { canPayOff, mayPayOff } from './can-pay-off'
import { PayOffDialog } from './pay-off-dialog'

type ActionProps = {
  transaction: Transaction | null | undefined
  isPaid: boolean
  /** After the payoff, e.g. close the edit dialog: the parcel it shows changed and the ones after it are gone. */
  onDone?: () => void
  children: (label: string, open: () => void) => ReactNode
}

export function PayOffInstallmentsAction(props: ActionProps) {
  // Today's zone is read only for a row that could qualify, so other rows cost no query.
  if (!mayPayOff(props.transaction, props.isPaid)) return null
  return <StillToCome {...props} transaction={props.transaction as Transaction} />
}

function StillToCome({ transaction, isPaid, onDone, children }: ActionProps & { transaction: Transaction }) {
  const { t } = useTranslation()
  const today = todayInTimezone(useEffectiveTimezone())
  const [open, setOpen] = useState(false)
  if (!canPayOff(transaction, isPaid, today)) return null
  return (
    <>
      {children(t('fork.installmentPayoff.action'), () => setOpen(true))}
      {open && <PayOffDialog parcel={transaction} onClose={() => setOpen(false)} onDone={onDone} />}
    </>
  )
}
