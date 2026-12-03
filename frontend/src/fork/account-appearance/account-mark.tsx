import { useQuery } from '@tanstack/react-query'

import { AccountIcon } from '@/components/account-icon'
import { accounts as accountsApi } from '@/lib/api'

/**
 * Fork #119: the account's tile (logo, own icon and colour, or type default) beside a name that comes with only an
 * id. Reads the accounts list the app already holds; draws nothing while it is not known.
 */
export function AccountMark({ accountId, size = 'xs', className }: { accountId: string | null | undefined; size?: 'xs' | 'sm'; className?: string }) {
  const { data } = useQuery({ queryKey: ['accounts'], queryFn: () => accountsApi.list() })
  const account = accountId ? data?.find((a) => a.id === accountId) : undefined
  return account ? <AccountIcon account={account} size={size} className={className} /> : null
}
