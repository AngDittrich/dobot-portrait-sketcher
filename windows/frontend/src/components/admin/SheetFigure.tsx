import type { AdminSheet, Calibration, CornerId } from '../../lib/api'
import type { Taken } from './boothDraft'

/** Marco del dibujo; la hoja se acomoda adentro con la proporción del papel. */
const VIEW = { width: 700, height: 330 }
const BOX = { width: 430, height: 262 }
const KEYS = ['tl', 'tr', 'bl', 'br'] as const
const NAMES = {
  tl: 'Superior izquierda',
  tr: 'Superior derecha',
  bl: 'Inferior izquierda',
  br: 'Inferior derecha',
} as const

/** La hoja de frente: qué esquinas ya están, cuál toca y dónde cae el retrato. */
export function SheetFigure({
  corners,
  paper,
  active,
  calibration,
}: {
  corners: Taken
  paper?: AdminSheet
  active: CornerId | null
  calibration: Calibration | null
}) {
  const ratio = calibration ? calibration.width_mm / calibration.height_mm : paper?.width_mm ? paper.width_mm / paper.height_mm : 279 / 216
  const width = Math.min(BOX.width, BOX.height * ratio)
  const height = width / ratio
  const left = (VIEW.width - width) / 2
  const top = (VIEW.height - height) / 2
  const right = left + width
  const bottom = top + height
  const spots = { tl: [left, top], tr: [right, top], bl: [left, bottom], br: [right, bottom] } as const
  const ready = active === null && calibration !== null
  const drawWidth = calibration ? (calibration.draw_width_mm / calibration.width_mm) * width : 0
  const drawHeight = calibration ? (calibration.draw_height_mm / calibration.height_mm) * height : 0

  function note(id: (typeof KEYS)[number]): string {
    if (id === active) return 'Aquí va la punta'
    if (id === 'br') return 'Se calcula sola'
    return corners[id] ? 'Tomada' : 'Falta'
  }

  return (
    <svg
      className={`calib-figure${ready ? ' is-ready' : ''}`}
      viewBox={`0 0 ${VIEW.width} ${VIEW.height}`}
      role="img"
      aria-label={ready ? 'La hoja con el retrato centrado' : KEYS.map((id) => `${NAMES[id]}: ${note(id)}`).join(', ')}
    >
      <rect className="calib-figure-sheet" x={left} y={top} width={width} height={height} />
      {ready && (
        <>
          <rect
            className="calib-figure-draw"
            x={(VIEW.width - drawWidth) / 2}
            y={(VIEW.height - drawHeight) / 2}
            width={drawWidth}
            height={drawHeight}
          />
          <text className="calib-figure-draw-name" x={VIEW.width / 2} y={VIEW.height / 2 + 5} textAnchor="middle">
            Retrato
          </text>
        </>
      )}
      {KEYS.map((id) => {
        const [x, y] = spots[id]
        const onLeft = id === 'tl' || id === 'bl'
        const onTop = id === 'tl' || id === 'tr'
        const now = id === active
        const set = id !== 'br' && Boolean(corners[id])
        return (
          <g key={id} className={now ? 'is-now' : set ? 'is-set' : ''}>
            {now && <circle className="calib-figure-ring" cx={x} cy={y} r={20} />}
            <circle className="calib-figure-spot" cx={x} cy={y} r={now ? 5 : 9} />
            {!ready && (
              <text x={onLeft ? x + 22 : x - 26} y={onTop ? y + 34 : y - 20} textAnchor={onLeft ? 'start' : 'end'}>
                {note(id)}
              </text>
            )}
          </g>
        )
      })}
    </svg>
  )
}
