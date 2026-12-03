// Fork #119: the colours offered for an account. Each keeps white (the icon) at 4.5:1 or better.
export const ACCOUNT_COLORS: { hex: string; name: string }[] = [
  { hex: '#0F766E', name: 'teal' },
  { hex: '#4338CA', name: 'indigo' },
  { hex: '#6D28D9', name: 'violet' },
  { hex: '#BE123C', name: 'rose' },
  { hex: '#B45309', name: 'amber' },
  { hex: '#047857', name: 'emerald' },
  { hex: '#0369A1', name: 'sky' },
  { hex: '#475569', name: 'slate' },
]

/** The tile colour of an account that has an icon but no colour yet. */
export const DEFAULT_ACCOUNT_COLOR = '#475569'

const channel = (value: number) => {
  const c = value / 255
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
}

/** WCAG contrast of white on `hex`. */
export function whiteContrast(hex: string): number {
  const n = parseInt(hex.slice(1), 16)
  const luminance = 0.2126 * channel((n >> 16) & 255) + 0.7152 * channel((n >> 8) & 255) + 0.0722 * channel(n & 255)
  return 1.05 / (luminance + 0.05)
}
