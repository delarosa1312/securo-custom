import { useState } from 'react'
import { Building2 } from 'lucide-react'
import { getAccountTypeConfig } from '@/lib/account-type-config'
import { cn } from '@/lib/utils'
import { CategoryIcon } from '@/components/category-icon'
import { DEFAULT_ACCOUNT_COLOR } from '@/fork/account-appearance/palette'

const SIZES = {
  xs: { tile: 'w-5 h-5', icon: 11 },
  sm: { tile: 'w-6 h-6', icon: 12 },
  md: { tile: 'w-8 h-8', icon: 14 },
  lg: { tile: 'w-10 h-10', icon: 18 },
} as const

const OWN_SIZE = { xs: 'xs', sm: 'sm', md: 'md', lg: 'lg' } as const

/**
 * Renders the institution logo for an account when one is available, then
 * its own icon and colour (fork #119), then the colored account-type icon. The image's `onError` swaps to the
 * type icon so a broken/blocked logo URL never leaves an empty tile.
 */
export function AccountIcon({
  account,
  size = 'md',
  className,
}: {
  account: { type: string; institution_logo_url?: string | null; icon?: string | null; color?: string | null }
  size?: keyof typeof SIZES
  className?: string
}) {
  const [errored, setErrored] = useState(false)
  const cfg = getAccountTypeConfig(account.type)
  const Icon = cfg.icon
  const logo = account.institution_logo_url
  const showImage = !!logo && !errored
  const { tile, icon } = SIZES[size]

  // Fork #119: a bank logo still wins; otherwise the account's own look; old accounts have neither.
  if (!showImage && (account.icon || account.color)) {
    return (
      <CategoryIcon
        icon={account.icon || cfgIconName(account.type)}
        color={account.color || DEFAULT_ACCOUNT_COLOR}
        size={OWN_SIZE[size]}
        className={cn(SIZES[size].tile, className)}
      />
    )
  }

  return (
    <div
      className={cn(
        tile,
        'rounded-lg flex items-center justify-center overflow-hidden shrink-0',
        showImage ? 'bg-white border border-border' : cfg.bg,
        className,
      )}
    >
      {showImage ? (
        <img
          src={logo!}
          alt=""
          className="w-full h-full object-contain"
          onError={() => setErrored(true)}
        />
      ) : (
        <Icon size={icon} className={cfg.color} />
      )}
    </div>
  )
}

const TYPE_ICON_NAME: Record<string, string> = {
  checking: 'building-2', savings: 'piggy-bank', credit_card: 'credit-card', loan: 'landmark', investment: 'trending-up', wallet: 'wallet',
}
const cfgIconName = (type: string) => TYPE_ICON_NAME[type] ?? 'building-2'

/**
 * Institution logo for a bank connection header. Falls back to a generic
 * bank icon when no logo is stored or the image fails to load.
 */
export function ConnectionLogo({
  logoUrl,
  className,
}: {
  logoUrl?: string | null
  className?: string
}) {
  const [errored, setErrored] = useState(false)
  const showImage = !!logoUrl && !errored

  return (
    <div
      className={cn(
        'w-8 h-8 rounded-lg flex items-center justify-center overflow-hidden shrink-0',
        showImage ? 'bg-white border border-border' : 'bg-muted',
        className,
      )}
    >
      {showImage ? (
        <img
          src={logoUrl!}
          alt=""
          className="w-full h-full object-contain"
          onError={() => setErrored(true)}
        />
      ) : (
        <Building2 size={14} className="text-muted-foreground" />
      )}
    </div>
  )
}
