import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import type { KeyboardEvent, PointerEvent } from 'react'
import type { BoothForm } from './boothDraft'

export type TipAxis = 'X+' | 'X-' | 'Y+' | 'Y-' | 'Z+' | 'Z-'

/** Milímetros por toque, o seguir mientras se mantiene apretado. */
export type TipSize = number | 'hold'

const SIZES = [0.1, 1, 5, 10]
/** mm/s. Bajar tiene su propio tope en el backend. */
const SPEEDS = [2, 5, 10, 20]

/** Los de Configuración que se notan al calibrar. Se guardan con la calibración. */
type SettingKey = 'lift_mm' | 'margin_mm' | 'speed_factor' | 'cp_draw'
const SETTINGS: { key: SettingKey; label: string; hint: string }[] = [
  { key: 'lift_mm', label: 'Subir pluma (mm)', hint: 'Cuánto se separa la pluma del papel para viajar sin rayar.' },
  { key: 'margin_mm', label: 'Margen (mm)', hint: 'Espacio en blanco alrededor del retrato.' },
  { key: 'speed_factor', label: 'Velocidad (%)', hint: 'Más lento marca mejor; más rápido tarda menos.' },
  { key: 'cp_draw', label: 'Suavizado', hint: 'De 0 a 100. Con 0 frena en cada punto. Más alto redondea las esquinas del trazo.' },
]

/** Vista desde arriba, como el mapa: X hacia arriba, Y hacia la izquierda. */
const ARROWS: { axis: TipAxis; area: string; label: string; name: string; icon: LucideIcon }[] = [
  { axis: 'X+', area: 'up', label: 'X+', name: 'Mover en X, más', icon: ArrowUp },
  { axis: 'Y+', area: 'left', label: 'Y+', name: 'Mover en Y, más', icon: ArrowLeft },
  { axis: 'Y-', area: 'right', label: 'Y-', name: 'Mover en Y, menos', icon: ArrowRight },
  { axis: 'X-', area: 'down', label: 'X-', name: 'Mover en X, menos', icon: ArrowDown },
  { axis: 'Z+', area: 'raise', label: 'Subir', name: 'Subir la punta', icon: ArrowUp },
  { axis: 'Z-', area: 'lower', label: 'Bajar', name: 'Bajar la punta', icon: ArrowDown },
]

/** Mover la punta por pasos o de forma continua, siempre a la vista mientras se calibra. */
export function TipPad({
  pose,
  size,
  onSize,
  speed,
  onSpeed,
  settings,
  settingKeys,
  onSetting,
  onNudge,
  onPress,
  onRelease,
  disabled,
}: {
  pose: number[]
  size: TipSize
  onSize: (size: TipSize) => void
  speed: number
  onSpeed: (speed: number) => void
  /** Solo en Calibración: los ajustes se guardan con las esquinas. */
  settings?: Pick<BoothForm, SettingKey>
  /** Cuáles se muestran. Sin esto, todos. */
  settingKeys?: SettingKey[]
  onSetting?: (key: SettingKey, value: string) => void
  onNudge: (axis: TipAxis) => void
  onPress: (axis: TipAxis) => void
  onRelease: () => void
  disabled: boolean
}) {
  const cells = [
    ['X', pose[0]],
    ['Y', pose[1]],
    ['Z', pose[2]],
  ] as const
  const continuous = size === 'hold'

  /** Un toque por paso; en Continuo, apretar mueve y soltar detiene. */
  function moveProps(axis: TipAxis) {
    if (!continuous) return { onClick: () => onNudge(axis) }
    return {
      onPointerDown: (event: PointerEvent<HTMLButtonElement>) => {
        if (event.button !== 0 || !event.isPrimary) return
        event.currentTarget.setPointerCapture(event.pointerId)
        onPress(axis)
      },
      onLostPointerCapture: onRelease,
      onKeyDown: (event: KeyboardEvent) => {
        if (event.key !== ' ' && event.key !== 'Enter') return
        event.preventDefault()
        if (!event.repeat) onPress(axis)
      },
      onKeyUp: onRelease,
      onBlur: onRelease,
    }
  }

  return (
    <aside
      className={continuous ? 'calib-pad is-hold' : 'calib-pad'}
      aria-label="Mover la punta"
      // En pantalla táctil, mantener apretado abriría el menú del navegador.
      onContextMenu={continuous ? (event) => event.preventDefault() : undefined}
    >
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
        <span id="calib-sizes-name">{continuous ? 'Avanza mientras lo aprietas' : 'Cada toque mueve (mm)'}</span>
        {SIZES.map((option) => (
          <button key={option} type="button" aria-pressed={size === option} onClick={() => onSize(option)}>
            {option}
          </button>
        ))}
        <button type="button" className="calib-hold" aria-pressed={continuous} onClick={() => onSize('hold')}>
          Continuo
        </button>
      </div>
      <div className="calib-arrows">
        {ARROWS.map(({ axis, area, label, name, icon: Icon }) => (
          <button
            key={axis}
            type="button"
            style={{ gridArea: area }}
            aria-label={name}
            disabled={disabled}
            {...moveProps(axis)}
          >
            <Icon size={19} aria-hidden="true" />
            {label}
          </button>
        ))}
        <label className="calib-speed">
          mm/s
          <select
            aria-label="Velocidad del modo Continuo, en mm por segundo"
            value={speed}
            disabled={!continuous}
            onChange={(event) => onSpeed(Number(event.target.value))}
          >
            {SPEEDS.map((option) => (
              <option key={option}>{option}</option>
            ))}
          </select>
        </label>
      </div>
      {settings && (
        <div className="calib-settings" role="group" aria-label="Ajustes del dibujo">
          {SETTINGS.filter(({ key }) => !settingKeys || settingKeys.includes(key)).map(({ key, label, hint }) => (
            <label key={key} title={hint}>
              {label}
              <input inputMode="decimal" value={settings[key]} onChange={(event) => onSetting?.(key, event.target.value)} />
            </label>
          ))}
        </div>
      )}
    </aside>
  )
}
