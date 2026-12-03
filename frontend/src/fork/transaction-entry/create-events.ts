// A transaction entry point that lives outside the layout (the command palette) asks for the dialog with a DOM
// event, so it needs no import of the layout and no `?new=1` reader on every page (#116).
export type CreateKind = 'expense' | 'income' | 'transfer'

export const CREATE_TRANSACTION_EVENT = 'fork:create-transaction'

export function requestCreateTransaction(kind: CreateKind = 'expense') {
  window.dispatchEvent(new CustomEvent<CreateKind>(CREATE_TRANSACTION_EVENT, { detail: kind }))
}
