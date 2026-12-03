// #117: which optional parts of the transaction dialog show, per user. Stored in the free-form `user.preferences`
// (no backend schema) under `transaction_fields`; a missing key means the default.
export type FieldMode = 'always' | 'collapsed' | 'hidden'

export const OPTIONAL_FIELDS = ['payee', 'notes', 'attachments', 'splits', 'accounting'] as const
export type OptionalField = (typeof OPTIONAL_FIELDS)[number]

export const FIELD_MODES: FieldMode[] = ['always', 'collapsed', 'hidden']
export const DEFAULT_FIELD_MODE: FieldMode = 'collapsed'
export const FIELD_PREFERENCE_KEY = 'transaction_fields'

export type FieldPreferences = Partial<Record<OptionalField, FieldMode>>

function isMode(value: unknown): value is FieldMode {
  return value === 'always' || value === 'collapsed' || value === 'hidden'
}

export function readFieldModes(preferences: Record<string, unknown> | null | undefined): Record<OptionalField, FieldMode> {
  const stored = (preferences?.[FIELD_PREFERENCE_KEY] ?? {}) as Record<string, unknown>
  const modes = {} as Record<OptionalField, FieldMode>
  for (const field of OPTIONAL_FIELDS) modes[field] = isMode(stored[field]) ? stored[field] : DEFAULT_FIELD_MODE
  return modes
}

/**
 * A field that holds a value is never hidden from the person editing it: hiding is for ordinary entry, and a
 * value the row already has must stay reachable (and is kept either way, since every field stays mounted).
 */
export function effectiveMode(mode: FieldMode, hasValue: boolean): FieldMode {
  return mode === 'hidden' && hasValue ? 'collapsed' : mode
}
