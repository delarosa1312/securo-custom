export const TEXT_SIZE_KEY = 'text_size'
export const TEXT_SIZES = ['normal', 'large', 'larger'] as const
export type TextSize = (typeof TEXT_SIZES)[number]
export const DEFAULT_TEXT_SIZE: TextSize = 'large'

/** Root font size as a percentage of the browser's, so every rem value scales with it. */
export const TEXT_SIZE_PERCENT: Record<TextSize, number> = { normal: 100, large: 112.5, larger: 125 }

export function readTextSize(preferences: Record<string, unknown> | undefined | null): TextSize {
  const value = preferences?.[TEXT_SIZE_KEY]
  return TEXT_SIZES.find((size) => size === value) ?? DEFAULT_TEXT_SIZE
}

export function applyTextSize(size: TextSize) {
  document.documentElement.style.fontSize = `${TEXT_SIZE_PERCENT[size]}%`
}
