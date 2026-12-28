/** Estilos de línea. La muestra es siempre la misma persona. */

export const DEFAULT_STYLE = 'retrato'

export const DRAWING_STYLES = [
  { id: 'retrato', label: 'Retrato', sample: '/ejemplos/retrato/base.webp' },
  { id: 'anime', label: 'Anime', sample: '/ejemplos/anime/base.webp' },
] as const

export type DrawingStyleId = (typeof DRAWING_STYLES)[number]['id']

export function isDrawingStyle(id: string): id is DrawingStyleId {
  return DRAWING_STYLES.some((style) => style.id === id)
}
