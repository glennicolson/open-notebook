// Colours for other people's cursors and avatars: the chart tokens, so they
// follow the theme (ADR-011) instead of fixed palette values.
const TOKENS = ['--chart-1', '--chart-2', '--chart-3', '--chart-4', '--chart-5']

export function hashKey(key: string): number {
  let hash = 0
  for (let i = 0; i < key.length; i++) {
    hash = (hash * 31 + key.charCodeAt(i)) >>> 0
  }
  return hash
}

export function personColor(key: string | number): { color: string; colorLight: string } {
  const index = (typeof key === 'number' ? key : hashKey(key)) % TOKENS.length
  const token = TOKENS[index]
  return {
    color: `var(${token})`,
    colorLight: `color-mix(in srgb, var(${token}) 25%, transparent)`,
  }
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  if (parts.length === 0) return '?'
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase()
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase()
}
