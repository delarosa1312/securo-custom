import { useCallback, useLayoutEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'
import { useAuth } from '@/contexts/auth-context'
import { auth as authApi } from '@/lib/api'
import { applyTextSize, readTextSize, TEXT_SIZE_KEY, type TextSize } from './text-size'

/** The person's text size, applied as the root font size, and a way to change it (saved on their preferences). */
export function useTextSize() {
  const { t } = useTranslation()
  const { user, updateUser } = useAuth()
  const size = readTextSize(user?.preferences as Record<string, unknown> | undefined)

  useLayoutEffect(() => {
    applyTextSize(size)
  }, [size])

  const chooseSize = useCallback(
    async (next: TextSize) => {
      if (!user) return
      applyTextSize(next)
      try {
        // Fresh read so a change made in another tab is not overwritten with a stale copy.
        const fresh = await authApi.me()
        const updated = await authApi.updateMe({
          preferences: { ...(fresh.preferences ?? {}), [TEXT_SIZE_KEY]: next },
        } as Parameters<typeof authApi.updateMe>[0])
        updateUser(updated)
      } catch {
        applyTextSize(size)
        toast.error(t('common.error'))
      }
    },
    [user, updateUser, size, t],
  )

  return { size, chooseSize }
}
