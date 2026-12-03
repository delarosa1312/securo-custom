import { ICON_MAP, isEmoji } from '@/lib/category-icons'

const TYPE_ICON_NAME: Record<string, string> = {
  checking: 'building-2', savings: 'piggy-bank', credit_card: 'credit-card', loan: 'landmark', investment: 'trending-up', wallet: 'wallet',
}

/**
 * Fork #119: what an account's own icon and colour draw, or null when it has neither. An icon that is neither an
 * emoji nor a catalogue name (the server only checks its shape) draws the type's icon, never a lookup that could
 * hit an inherited property of the map.
 */
export function ownLook(account: { type: string; icon?: string | null; color?: string | null }): { icon: string; color: string | null } | null {
  if (!account.icon && !account.color) return null
  const known = !!account.icon && (isEmoji(account.icon) || Object.hasOwn(ICON_MAP, account.icon))
  return { icon: known ? account.icon! : (TYPE_ICON_NAME[account.type] ?? 'building-2'), color: account.color ?? null }
}
