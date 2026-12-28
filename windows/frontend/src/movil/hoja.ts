import type { AdminSheet, Calibration, CornerPose, SavedCorners, SpotId } from '../lib/api'

/**
 * La hoja a partir de tres esquinas. Son las mismas cuentas y límites que
 * `backend/app/robot/frame.py` y `sheet.py`: si cambian allá, cambian aquí.
 */
export const REACH_MAX = 440
export const REACH_MIN = 170
const J1_LIMIT = 160
const MIN_SIDE = 40
const PORTRAIT = 1.45
const SQUARE_TOLERANCE = 5
const ADJUST_WARN = 3
const LEVEL_WARN = 1.5
const SAFE_DEPTH = 240
const SHEET_MARGIN = 8

/** Etiqueta, lado corto y lado largo en mm. */
const PAPERS: Record<string, [string, number, number]> = {
  a6: ['A6', 105, 148],
  a5: ['A5', 148, 210],
  media_carta: ['Media carta', 140, 216],
  a4: ['A4', 210, 297],
  carta: ['Carta', 216, 279],
}

/** Sin medida estándar: el tamaño sale de las esquinas. */
const LIBRE = 'libre'

const SPOTS: Record<SpotId, [number, number]> = {
  tl: [0, 0],
  tr: [1, 0],
  bl: [0, 1],
  br: [1, 1],
  center: [0.5, 0.5],
}
const NAMES = [
  ['tl', 'superior izquierda'],
  ['tr', 'superior derecha'],
  ['bl', 'inferior izquierda'],
  ['br', 'inferior derecha'],
] as const

const degrees = (radians: number) => (radians * 180) / Math.PI
const round = (value: number, digits: number) => Number(value.toFixed(digits))

const standard: AdminSheet[] = Object.entries(PAPERS).map(([id, [label, short, long]]) => {
  const width = Math.min(long - 2 * SHEET_MARGIN, (short - 2 * SHEET_MARGIN) / PORTRAIT)
  const fits = short <= SAFE_DEPTH
  return {
    id,
    label,
    short_mm: short,
    long_mm: long,
    width_mm: long,
    height_mm: short,
    draw_width_mm: round(width, 1),
    draw_height_mm: round(width * PORTRAIT, 1),
    fits,
    reason: fits ? '' : `${label} no cabe de frente al fondo`,
  }
})

export const papers: AdminSheet[] = [
  ...standard,
  {
    id: LIBRE,
    label: 'Libre',
    short_mm: 0,
    long_mm: 0,
    width_mm: 0,
    height_mm: 0,
    draw_width_mm: 0,
    draw_height_mm: 0,
    fits: true,
    reason: 'Cualquier medida: la dan las esquinas',
  },
]

export type Quad = Record<'tl' | 'tr' | 'bl' | 'br', CornerPose> & {
  width: number
  height: number
  label: string
  sheet: string
  /** Lo que la medida se aparta del papel elegido. */
  off: number
  /** El ángulo tocado y cuánto se movió una esquina para dejarlo en 90°. */
  angle: number
  shift: number
  leveled: boolean
}

type Vec = [number, number, number]

const vec = (from: CornerPose, to: CornerPose): Vec => [to.x - from.x, to.y - from.y, to.z - from.z]
const dot = (a: Vec, b: Vec) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
const add = (a: Vec, b: Vec): Vec => [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
const times = (a: Vec, k: number): Vec => [a[0] * k, a[1] * k, a[2] * k]
const length = (a: Vec) => Math.hypot(...a)

function valid(corner: CornerPose | undefined): corner is CornerPose {
  return Boolean(corner) && [corner!.x, corner!.y, corner!.z, corner!.r].every((v) => Number.isFinite(v) && Math.abs(v) <= 2000)
}

export function quadFrom(corners: SavedCorners | null | undefined): Quad {
  const { tl, tr, bl, br_z: brZ, sheet = '' } = corners ?? {}
  if (!valid(tl) || !valid(tr) || !valid(bl)) throw new Error('faltan esquinas: enseña las tres')
  if (sheet !== LIBRE && !PAPERS[sheet]) throw new Error('elige el tamaño de la hoja')
  const right = vec(tl, tr)
  const down = vec(tl, bl)
  const width = length(right)
  const height = length(down)
  if (width < MIN_SIDE || height < MIN_SIDE) {
    throw new Error(
      `la hoja mide ${width.toFixed(0)} × ${height.toFixed(0)} mm: alguna esquina quedó repetida o muy cerca de otra`,
    )
  }
  const theta = Math.acos(Math.max(-1, Math.min(1, dot(right, down) / (width * height))))
  const angle = degrees(theta)
  if (Math.abs(angle - 90) > SQUARE_TOLERANCE) {
    throw new Error(
      `las esquinas forman un ángulo de ${angle.toFixed(0)}° y deben ser 90°: vuelve a enseñar la que quedó chueca`,
    )
  }
  // El rectángulo más cercano: cada lado gira la mitad de lo que falta, dentro de su plano.
  const half = (theta - Math.PI / 2) / 2
  const e1 = times(right, 1 / width)
  const e2 = times(down, 1 / height)
  const turn = (from: Vec, toward: Vec, side: number): Vec => {
    // La parte de `toward` perpendicular a `from`.
    const across = add(toward, times(from, -dot(from, toward)))
    return add(times(from, side * Math.cos(half)), times(across, (side * Math.sin(half)) / length(across)))
  }
  const u = turn(e1, e2, width)
  const v = turn(e2, e1, height)
  const start: Vec = [tl.x, tl.y, tl.z]
  const mean = times(add(add(right, down), times(add(u, v), -1)), 1 / 3)
  const place = (offset: Vec, r: number): CornerPose => {
    const [x, y, z] = add(add(start, offset), mean)
    return { x, y, z, r }
  }
  const fitted = {
    tl: place([0, 0, 0], tl.r),
    tr: place(u, tr.r),
    bl: place(v, bl.r),
    br: place(add(u, v), tr.r + bl.r - tl.r),
  }
  const moved = [
    length(vec(fitted.tl, tl)),
    length(vec(fitted.tr, tr)),
    length(vec(fitted.bl, bl)),
    length(add([fitted.br.x, fitted.br.y, fitted.br.z], times(add(add(start, right), down), -1))),
  ]
  if (brZ != null) {
    if (!(Math.abs(brZ) <= 2000)) throw new Error('una altura de la hoja se sale del rango')
    fitted.br.z = brZ
  }
  const [label, short, long] = PAPERS[sheet] ?? ['Libre', Math.min(width, height), Math.max(width, height)]
  const off = Math.max(Math.abs(Math.max(width, height) - long), Math.abs(Math.min(width, height) - short))
  return { ...fitted, width, height, label, sheet, off, angle, shift: Math.max(...moved), leveled: brZ != null }
}

/** Punto de la hoja: `a` a lo ancho y `b` a lo alto, de 0 a 1. */
function at(quad: Quad, a: number, b: number): CornerPose {
  const mix = (key: keyof CornerPose) =>
    (1 - a) * (1 - b) * quad.tl[key] + a * (1 - b) * quad.tr[key] + (1 - a) * b * quad.bl[key] + a * b * quad.br[key]
  return { x: mix('x'), y: mix('y'), z: mix('z'), r: mix('r') }
}

export function spot(quad: Quad, id: SpotId): CornerPose {
  if (!SPOTS[id]) throw new Error('ese punto de la hoja no existe')
  return at(quad, ...SPOTS[id])
}

/** Por qué el brazo no llega a la hoja. Vacío si llega. */
export function reachErrors(quad: Quad): string[] {
  const errors: string[] = []
  for (const [id, label] of NAMES) {
    const { x, y } = quad[id]
    const radius = Math.hypot(x, y)
    if (radius > REACH_MAX) {
      errors.push(`la esquina ${label} queda a ${radius.toFixed(0)} mm del eje; el brazo llega a ${REACH_MAX}`)
    }
    const angle = degrees(Math.atan2(y, x))
    if (Math.abs(angle) > J1_LIMIT) errors.push(`la esquina ${label} queda detrás del robot (${angle.toFixed(0)}°)`)
  }
  // Vista desde arriba, de lo ancho a lo alto se gira como el reloj.
  const { tl, tr, bl } = quad
  if ((tr.x - tl.x) * (bl.y - tl.y) - (tr.y - tl.y) * (bl.x - tl.x) > 0) {
    errors.push(
      'las esquinas quedaron al revés y el dibujo saldría en espejo: ' +
        'cambia la superior derecha por la inferior izquierda',
    )
  }
  return errors
}

export function summary(corners: SavedCorners, margin: number): Calibration {
  const quad = quadFrom(corners)
  const warnings: string[] = []
  let nearest = Infinity
  for (let i = 0; i <= 40; i++) {
    const t = i / 40
    for (const [a, b] of [[t, 0], [1, t], [t, 1], [0, t]]) {
      const { x, y } = at(quad, a, b)
      nearest = Math.min(nearest, Math.hypot(x, y))
    }
  }
  if (nearest < REACH_MIN) {
    warnings.push(
      `el borde de la hoja pasa a ${nearest.toFixed(0)} mm del eje: junto a la columna el brazo puede no llegar. ` +
        'Prueba esa zona con Ir aquí',
    )
  }
  const twist = Math.abs(quad.tl.z + quad.br.z - quad.tr.z - quad.bl.z)
  if (quad.leveled && twist > LEVEL_WARN) {
    warnings.push(
      `las cuatro alturas no forman una hoja plana: se tuercen ${twist.toFixed(1)} mm. Vuelve a medir la que se vea distinta`,
    )
  }
  if (quad.off > ADJUST_WARN) {
    warnings.push(
      `la medida se aparta ${quad.off.toFixed(0)} mm de ${quad.label}. ` +
        'Revisa el tamaño elegido, las esquinas y que el lápiz esté centrado',
    )
  }
  if (quad.shift > ADJUST_WARN) {
    warnings.push(
      `las esquinas forman ${quad.angle.toFixed(1)}° en vez de 90° y hubo que mover una ${quad.shift.toFixed(1)} mm. ` +
        'Vuelve a tomarlas; si sigue igual, el lápiz está descentrado',
    )
  }
  const angle = degrees(Math.atan2(quad.tr.y - quad.tl.y, quad.tr.x - quad.tl.x)) + 45
  const tilt = angle - 90 * Math.floor(angle / 90) - 45
  const usableWidth = quad.width - 2 * margin
  const usableHeight = quad.height - 2 * margin
  if (usableWidth <= 0 || usableHeight <= 0) throw new Error('el margen no deja espacio para el dibujo')
  const drawWidth = Math.max(20, Math.min(usableWidth, usableHeight / PORTRAIT))
  const scale = Math.min(usableWidth / drawWidth, usableHeight / (drawWidth * PORTRAIT))
  const width = drawWidth * scale
  const height = width * PORTRAIT
  const a = (1 - width / quad.width) / 2
  const b = (1 - height / quad.height) / 2
  const point = (id: SpotId) => {
    const { x, y, z, r } = spot(quad, id)
    return [x, y, z, r].map((value) => round(value, 2))
  }
  return {
    width_mm: round(quad.width, 1),
    height_mm: round(quad.height, 1),
    orientation: quad.width >= quad.height ? 'horizontal' : 'vertical',
    angle_deg: 90,
    raw_angle_deg: round(quad.angle, 1),
    paper: { id: quad.sheet, label: quad.label, diff_mm: round(quad.off, 1), matches: true },
    draw_width_mm: round(width, 1),
    draw_height_mm: round(height, 1),
    points: { tl: point('tl'), tr: point('tr'), bl: point('bl'), br: point('br'), center: point('center') },
    draw_box: [[a, b], [1 - a, b], [1 - a, 1 - b], [a, 1 - b]].map(([u, v]) => {
      const { x, y } = at(quad, u, v)
      return [round(x, 2), round(y, 2)]
    }),
    tilt_deg: round(tilt, 1),
    errors: reachErrors(quad),
    warnings,
  }
}

/**
 * Recorta un paso al anillo donde llega el brazo. `null` si ya está en el borde
 * y el paso sigue hacia afuera. Si la punta ya estaba fuera, deja volver.
 */
export function clipReach(x0: number, y0: number, x1: number, y1: number): [number, number] | null {
  const before = Math.hypot(x0, y0)
  const after = Math.hypot(x1, y1)
  if (after >= REACH_MIN && after <= REACH_MAX) return [x1, y1]
  if ((before < REACH_MIN && after > before) || (before > REACH_MAX && after < before)) return [x1, y1]
  const inner = after < REACH_MIN
  if (inner ? before <= REACH_MIN + 1 : before >= REACH_MAX - 1) return null
  const radius = inner ? REACH_MIN : REACH_MAX
  const dx = x1 - x0
  const dy = y1 - y0
  const a = dx * dx + dy * dy
  const b = 2 * (x0 * dx + y0 * dy)
  const root = Math.sqrt(Math.max(0, b * b - 4 * a * (before * before - radius * radius)))
  const t = inner ? (-b - root) / (2 * a) : (-b + root) / (2 * a)
  return [x0 + t * dx, y0 + t * dy]
}
