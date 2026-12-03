import { useLocation } from 'react-router-dom'
import { useAuth } from '@/contexts/auth-context'
import { pageKey, readFullWidth } from './page-width'

/** The current page's key and whether it is full width for this user. */
export function usePageWidth() {
  const { pathname } = useLocation()
  const { user } = useAuth()
  const key = pageKey(pathname)
  return { pageKey: key, fullWidth: readFullWidth(user?.preferences as Record<string, unknown> | undefined, key) }
}
