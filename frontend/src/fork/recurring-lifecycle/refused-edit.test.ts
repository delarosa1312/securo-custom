// Fork #58: a plain schedule's refused save shows the API's sentence for a 422; anything else keeps "Error".
import { describe, expect, it } from 'vitest'

import { refusedEditMessage } from './refused-edit'

const failure = (status: number, detail: unknown) => ({ response: { status, data: { detail } } })
const TOO_EARLY = 'The earlier part of "Synthetic Rent" ends on Feb 9, 2027; this part cannot start before Feb 10, 2027.'

describe('refusedEditMessage', () => {
  it('shows the reason of a 422 with a sentence', () => {
    expect(refusedEditMessage(failure(422, TOO_EARLY), 'Error')).toBe(TOO_EARLY)
  })

  it('keeps the fallback otherwise', () => {
    expect(refusedEditMessage(failure(422, [{ msg: 'Field required', loc: ['body', 'amount'] }]), 'Error')).toBe('Error')
    expect(refusedEditMessage(failure(400, 'Choose either a category or a split across categories'), 'Error')).toBe('Error')
    expect(refusedEditMessage(new Error('Network Error'), 'Error')).toBe('Error')
    expect(refusedEditMessage(null, 'Error')).toBe('Error')
  })
})
