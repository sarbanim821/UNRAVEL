export const MAX_CODE_CHARS = 100_000
export const WARN_RATIO = 0.85

export function checkCodeSize(code, maxChars = MAX_CODE_CHARS) {
  const length = typeof code === 'string' ? code.length : 0
  const exceeded = length > maxChars
  const warning = !exceeded && length >= Math.floor(maxChars * WARN_RATIO)
  const excess = exceeded ? length - maxChars : 0
  const remaining = exceeded ? 0 : maxChars - length
  const message = exceeded
    ? `Code exceeds the ${maxChars.toLocaleString('en-US')}-character limit (${length.toLocaleString('en-US')} / ${maxChars.toLocaleString('en-US')}). Remove ${excess.toLocaleString('en-US')} character${excess === 1 ? '' : 's'} to update the flowchart.`
    : null

  return { length, maxChars, exceeded, warning, remaining, excess, message }
}
