import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Minus, Plus } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

export type TipAxis = 'X+' | 'X-' | 'Y+' | 'Y-' | 'Z+' | 'Z-' | 'J4+' | 'J4-'

const SIZES = [0.1, 1, 5, 10]

/** Vista desde arriba, como el mapa: X hacia arriba, Y hacia la izquierda. */
const ARROWS: { axis: TipAxis; area: string; label: string; name: string; icon: LucideIcon }[] = [
  { axis: 'X+', area: 'up', label: 'X+', name: 'Mover en X, más', icon: ArrowUp },
  { axis: 'Y+', area: 'left', label: 'Y+', name: 'Mover en Y, más', icon: ArrowLeft },
  { axis: 'Y-', area: 'right', label: 'Y-', name: 'Mover en Y, menos', icon: ArrowRight },
  { axis: 'X-', area: 'down', label: 'X-', name: 'Mover en X, menos', icon: ArrowDown },
  { axis: 'Z+', area: 'raise', label: 'Subir', name: 'Subir la punta', icon: ArrowUp },
  { axis: 'Z-', area: 'lower', label: 'Bajar', name: 'Bajar la punta', icon: ArrowDown },
]

/** Pasos cortos de la punta, siempre a la vista mientras se calibra. */
export function TipPad({
  pose,
  angle,
  size,
  onSize,
  j4,
  onJ4,
  onJ4Done,
  onTakeJ4,
  onNudge,
  locked,
  disabled,
}: {
  pose: number[]
  angle?: number
  size: number
  onSize: (size: number) => void
  j4: string
  onJ4: (value: string) => void
  onJ4Done: () => void
  onTakeJ4: () => void
  onNudge: (axis: TipAxis) => void
  locked: boolean
  disabled: boolean
}) {
  const cells = [
    ['X', pose[0]],
    ['Y', pose[1]],
    ['Z', pose[2]],
    ['J4', angle],
  ] as const
  return (
    <aside className="calib-pad" aria-label="Mover la punta">
      <h3>Mover la punta</h3>
      <dl className="calib-pose">
        {cells.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{typeof value === 'number' ? value.toFixed(1) : '--'}</dd>
          </div>
        ))}
      </dl>
      <div className="calib-sizes" role="group" aria-labelledby="calib-sizes-name">
        <span id="calib-sizes-name">Cada toque mueve (mm o grados)</span>
        {SIZES.map((option) => (
          <button key={option} type="button" aria-pressed={size === option} onClick={() => onSize(option)}>
            {option}
          </button>
        ))}
      </div>
      <div className="calib-arrows">
        {ARROWS.map(({ axis, area, label, name, icon: Icon }) => (
          <button
            key={axis}
            type="button"
            style={{ gridArea: area }}
            aria-label={name}
            disabled={disabled}
            onClick={() => onNudge(axis)}
          >
            <Icon size={19} aria-hidden="true" />
            {label}
          </button>
        ))}
      </div>
      <div className="calib-turn">
        <label>
          Giro de la hoja (J4)
          <input
            inputMode="decimal"
            value={j4}
            disabled={locked}
            onChange={(event) => onJ4(event.target.value)}
            onBlur={onJ4Done}
          />
        </label>
        <button type="button" aria-label="Menos giro" disabled={disabled} onClick={() => onNudge('J4-')}>
          <Minus size={19} aria-hidden="true" />
        </button>
        <button type="button" aria-label="Más giro" disabled={disabled} onClick={() => onNudge('J4+')}>
          <Plus size={19} aria-hidden="true" />
        </button>
        <button type="button" className="calib-turn-take" disabled={disabled} onClick={onTakeJ4}>
          Usar el giro actual
        </button>
      </div>
    </aside>
  )
}
