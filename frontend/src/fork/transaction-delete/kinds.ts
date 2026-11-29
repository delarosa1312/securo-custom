// Fork #33: the proposal kinds of the transaction delete tools. Kept apart from proposal.ts so
// lib/agent-proposals.ts can import them without importing the API client.
export const TRANSACTION_DELETE_KINDS = ['delete_transaction', 'cancel_installments'] as const

export type TransactionDeleteKind = (typeof TRANSACTION_DELETE_KINDS)[number]

export function isTransactionDeleteKind(kind: unknown): kind is TransactionDeleteKind {
  return (TRANSACTION_DELETE_KINDS as readonly unknown[]).includes(kind)
}
