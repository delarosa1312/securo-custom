// Fork #53 (D-020, Matheus 2026-11-29 "Add anyway" button): a new-transaction card that knows of the same row already
// recorded (from its preview, or from the server's refusal at Apply) shows it and asks "Add anyway", which lets
// through only the rows shown.
import { useState } from 'react'

import type { ProposalData } from '@/lib/agent-proposals'

import { alreadyRecordedIn } from './create-checked'
import type { RecordedRow, RepeatFields } from './types'

export type RepeatGuard = {
  fields: RepeatFields
  /** An identical row is known: the button reads "Add anyway". */
  flagged: boolean
  /** The rows shown, sent with "Add anyway" so the server refuses only one recorded since. */
  acknowledged: string[]
  /** True when the error was the server's repeat refusal, which turns the card into the flagged state. */
  caught: (error: unknown) => boolean
}

export function useRepeatGuard(data: ProposalData): RepeatGuard {
  const [found, setFound] = useState<RecordedRow[] | null>(null)
  if (data.kind !== 'create_transaction') return { fields: {}, flagged: false, acknowledged: [], caught: () => false }
  const preview = data as RepeatFields
  const fields: RepeatFields = {
    already_recorded: found?.length ? found : preview.already_recorded,
    similar_recorded: preview.similar_recorded,
  }
  return {
    fields,
    flagged: !!fields.already_recorded?.length || found !== null,
    acknowledged: (fields.already_recorded ?? []).map((row) => row.id),
    caught: (error) => {
      const rows = alreadyRecordedIn(error)
      if (rows === null) return false
      setFound(rows)
      return true
    },
  }
}
