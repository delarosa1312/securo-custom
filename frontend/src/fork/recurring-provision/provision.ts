// Fork #99: when the recurring form may offer the Provision switch (the backend's provisions.check).
export type ProvisionBlock = 'notExpense' | 'noCategory' | 'split' | 'notSpending' | 'severalAMonth' | null

const SEVERAL_A_MONTH = ['weekly', 'biweekly']

export function provisionBlock(form: {
  isExpense: boolean
  hasCategory: boolean
  isSplit: boolean
  frequency: string
  // The category is treated as a transfer or ignored: it has no spending to net.
  notSpending?: boolean
}): ProvisionBlock {
  if (!form.isExpense) return 'notExpense'
  if (form.isSplit) return 'split'
  if (!form.hasCategory) return 'noCategory'
  if (form.notSpending) return 'notSpending'
  if (SEVERAL_A_MONTH.includes(form.frequency)) return 'severalAMonth'
  return null
}
