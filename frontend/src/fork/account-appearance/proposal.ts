import type { TFunction } from 'i18next'
import { accounts } from '@/lib/api'
import type { ProposalData } from '@/lib/agent-proposals'

// Fork #119: the in-app card for `propose_set_account_appearance`.

export const SET_ACCOUNT_APPEARANCE_KIND = 'set_account_appearance'

const changesOf = (data: ProposalData) => (data.changes || {}) as Record<string, string | null>

export function setAccountAppearanceSummary(data: ProposalData, t: TFunction): string {
  const name = String(((data.target || {}) as Record<string, unknown>).name ?? '?')
  const changes = changesOf(data)
  const parts = [
    'icon' in changes && (changes.icon ? t('fork.accountAppearance.proposal.icon', { icon: changes.icon }) : t('fork.accountAppearance.proposal.noIcon')),
    'color' in changes && (changes.color ? t('fork.accountAppearance.proposal.color', { color: changes.color }) : t('fork.accountAppearance.proposal.noColor')),
  ].filter(Boolean)
  return t('fork.accountAppearance.proposal.summary', { name, changes: parts.join(', ') })
}

export async function applySetAccountAppearance(data: ProposalData): Promise<string> {
  const id = String((data.target as Record<string, unknown>).id)
  await accounts.update(id, changesOf(data))
  return id
}
