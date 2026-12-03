import { Maximize2, Minimize2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'
import { useAuth } from '@/contexts/auth-context'
import { auth as authApi } from '@/lib/api'
import { PAGE_WIDTH_PREFERENCE_KEY } from './page-width'

/** The icon button in the top bar that switches the current page between full width and the 1280 px box. */
export function PageWidthToggle({ pageKey, fullWidth }: { pageKey: string; fullWidth: boolean }) {
  const { t } = useTranslation()
  const { updateUser } = useAuth()
  const Icon = fullWidth ? Minimize2 : Maximize2
  const label = t(fullWidth ? 'fork.pageWidth.useBox' : 'fork.pageWidth.useFull')

  const toggle = async () => {
    try {
      // Fresh read so a change made in another tab or on another page is not overwritten with a stale copy.
      const fresh = await authApi.me()
      const prefs = (fresh.preferences ?? {}) as Record<string, unknown>
      const stored = (prefs[PAGE_WIDTH_PREFERENCE_KEY] ?? {}) as Record<string, boolean>
      const updated = await authApi.updateMe({
        preferences: { ...prefs, [PAGE_WIDTH_PREFERENCE_KEY]: { ...stored, [pageKey]: !fullWidth } },
      } as Parameters<typeof authApi.updateMe>[0])
      updateUser(updated)
    } catch {
      toast.error(t('common.error'))
    }
  }

  return (
    <button
      type="button"
      onClick={() => void toggle()}
      title={label}
      aria-label={label}
      aria-pressed={fullWidth}
      data-testid="page-width-toggle"
      className="inline-flex h-9 w-9 items-center justify-center rounded-full border border-border/60 text-muted-foreground transition-colors hover:bg-muted/50 hover:text-foreground"
    >
      <Icon size={16} />
    </button>
  )
}
