// Fork #99: when the recurring form may offer the Provision switch (the backend's provisions.check).
export type ProvisionBlock = 'notExpense' | 'noCategory' | 'split' | 'severalAMonth' | null

const SEVERAL_A_MONTH = ['weekly', 'biweekly']

export function provisionBlock(form: {
  isExpense: boolean
  hasCategory: boolean
  isSplit: boolean
  frequency: string
}): ProvisionBlock {
  if (!form.isExpense) return 'notExpense'
  if (form.isSplit) return 'split'
  if (!form.hasCategory) return 'noCategory'
  if (SEVERAL_A_MONTH.includes(form.frequency)) return 'severalAMonth'
  return null
}
