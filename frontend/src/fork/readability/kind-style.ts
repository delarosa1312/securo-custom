import { ArrowDownLeft, ArrowLeftRight, ArrowUpRight, type LucideIcon } from 'lucide-react'
import type { CreateKind } from '@/fork/transaction-entry/create-events'

/** Income green, expense red (the amount tokens, so every theme works), transfer in the accent colour. */
export const KIND_TEXT_CLASS: Record<CreateKind, string> = {
  income: 'text-amount-positive',
  expense: 'text-amount-negative',
  transfer: 'text-primary',
}

export const KIND_ICON: Record<CreateKind, LucideIcon> = {
  income: ArrowDownLeft,
  expense: ArrowUpRight,
  transfer: ArrowLeftRight,
}
