import { describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'

import i18n from '@/lib/i18n'
import { renderWithProviders } from '@/test/utils'

import { FxChangeRow, FxRuleLine } from './FxRuleLine'
import { fxRuleText } from './text'

vi.mock('./api', () => ({
  useProjectionRates: (accountIds?: string[]) => ({
    data: accountIds?.length
      ? { date: '2026-11-20', primary_currency: 'BRL', rates: [] }
      : {
          date: '2026-11-20',
          primary_currency: 'BRL',
          rates: [{ currency: 'EUR', rate: 8 }, { currency: 'USD', rate: 6 }],
        },
  }),
}))

const data = { date: '2026-11-20', primary_currency: 'BRL', rates: [{ currency: 'USD', rate: 6 }] }

describe('the exchange-rate line (#20)', () => {
  it('names the currency, today\'s rate and its date, in English and Brazilian Portuguese', () => {
    expect(fxRuleText(data, 'en-US', 'en-US', i18n.getFixedT('en'))).toBe(
      'USD after today at today\'s rate: 1 USD = R$6.00 (Nov 20). Past balances use each day\'s rate.',
    )
    expect(fxRuleText(data, 'pt-BR', 'pt-BR', i18n.getFixedT('pt-BR'))?.replace(/\u00a0/g, ' ')).toBe(
      'USD após hoje à cotação de hoje: 1 USD = R$ 6,00 (20 de nov.). Saldos passados usam a cotação de cada dia.',
    )
  })

  it('keeps the significant digits of a rate below one', () => {
    const peso = { date: '2026-11-20', primary_currency: 'BRL', rates: [{ currency: 'CLP', rate: 0.0062 }] }
    expect(fxRuleText(peso, 'en-US', 'en-US', i18n.getFixedT('en'))).toContain('1 CLP = R$0.0062 (Nov 20)')
  })

  it('shows nothing without a foreign currency in view', () => {
    expect(fxRuleText({ ...data, rates: [] }, 'en-US', 'en-US', i18n.getFixedT('en'))).toBeNull()
    renderWithProviders(<FxRuleLine accountIds={['checking']} locale="en-US" dateLocale="en-US" />)
    expect(screen.queryByTestId('fx-rule-line')).toBeNull()
  })

  it('lists every foreign currency in view', () => {
    renderWithProviders(<FxRuleLine locale="en-US" dateLocale="en-US" />)
    expect(screen.getByTestId('fx-rule-line').textContent).toContain('EUR and USD after today')
  })

  it('adds the rate change to the tooltip only when there is one', () => {
    const { rerender } = renderWithProviders(
      <FxChangeRow value={20} currency="BRL" locale="en-US" masked={false} mask="•••" />,
    )
    expect(screen.getByTestId('fx-change-row').textContent).toBe('Exchange-rate change: +R$20.00')
    rerender(<FxChangeRow value={0} currency="BRL" locale="en-US" masked={false} mask="•••" />)
    expect(screen.queryByTestId('fx-change-row')).toBeNull()
  })
})
