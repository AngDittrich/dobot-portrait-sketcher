import { useState } from 'react'
import type { AdminStatus, Calibration, CornerPose, Corners, SpotId } from '../../lib/api'
import type { AdminActions } from '../../hooks/useAdminActions'
import type { Taken } from './boothDraft'

/**
 * La altura de la pluma, punto por punto. El brazo va a una esquina y se queda
 * unos milímetros arriba; se baja con las flechas hasta que toque y se toma.
 */

const SPOTS: { id: SpotId; label: string }[] = [
  { id: 'tl', label: 'Superior izquierda' },
  { id: 'tr', label: 'Superior derecha' },
  { id: 'center', label: 'Centro' },
  { id: 'bl', label: 'Inferior izquierda' },
  { id: 'br', label: 'Inferior derecha' },
]
const NEXT: Record<SpotId, SpotId> = { tl: 'tr', tr: 'br', br: 'bl', bl: 'bl', center: 'center' }
type Spots = Exclude<SpotId, 'center'>
/** A qué altura sobre lo guardado se detiene. Más si ese punto nunca se tocó. */
const GAP = 2
const GAP_UNKNOWN = 5
/** Más lejos que esto, la punta está en otro lado. */
const NEAR = 3
const FINE = 0.1

/** Lo guardado ya está puesto a escuadra: se compara con la hoja calculada, a dos decimales. */
function same(a: CornerPose | undefined, b: number[]): boolean {
  return Boolean(a) && [a!.x, a!.y, a!.z].every((value, i) => Math.abs(value - b[i]) < 0.02)
}

export function HeightStep({
  corners,
  sheet,
  calibration,
  status,
  actions,
  lift,
  disabled,
  onHeights,
  onMoving,
  onArrive,
  onNext,
}: {
  corners: Taken
  sheet: Corners | null
  calibration: Calibration | null
  status: AdminStatus | null
  actions: AdminActions
  lift: number
  disabled: boolean
  onHeights: (next: Taken) => void
  onMoving: (on: boolean) => void
  onArrive: () => void
  onNext: () => void
}) {
  const [spot, setSpot] = useState<SpotId>('tl')
  const [working, setWorking] = useState(false)
  const measured = corners.br_z != null

  if (!sheet || !calibration) {
    return (
      <>
        <h2>Altura de la pluma</h2>
        <p>Primero toma las tres esquinas de la hoja.</p>
      </>
    )
  }

  // Las esquinas guardadas valen para la pila de ese día: aquí se mide la de hoy.
  const saved = status?.frame?.corners
  const points = calibration.points
  const stored =
    same(saved?.tl, points.tl) && same(saved?.tr, points.tr) && same(saved?.bl, points.bl) && saved?.br_z === sheet.br_z
  const drop = stored ? (status?.stack?.drop_mm ?? 0) : 0
  const today: Record<Spots, number> = {
    tl: sheet.tl.z - drop,
    tr: sheet.tr.z - drop,
    bl: sheet.bl.z - drop,
    br: (sheet.br_z ?? points.br[2]) - drop,
  }
  const height = (id: SpotId) =>
    id === 'center' ? (today.tl + today.tr + today.bl + today.br) / 4 : today[id]
  const known = (id: SpotId) =>
    id === 'center' || id === 'br' ? measured : true

  const live = status?.pose ?? []
  const away = (x: number, y: number) => Math.hypot(x - points[spot][0], y - points[spot][1])
  const above = live.length >= 3 ? live[2] - height(spot) : NaN
  // Al recorrer el borde también pasa por aquí, pero más arriba.
  const here = live.length >= 3 && away(live[0], live[1]) <= NEAR && above < GAP_UNKNOWN + 0.5

  /** Solo se escribe lo medido: una altura calculada se sigue calculando. */
  function write(next: Record<Spots, number>, taken?: SpotId) {
    if (!corners.tl || !corners.tr || !corners.bl) return
    onHeights({
      tl: { ...corners.tl, z: next.tl },
      tr: { ...corners.tr, z: next.tr },
      bl: { ...corners.bl, z: next.bl },
      br_z: taken === 'br' || measured ? next.br : undefined,
    })
  }

  /** Sube o baja las cuatro parejo. */
  function shift(mm: number) {
    write({ tl: today.tl + mm, tr: today.tr + mm, bl: today.bl + mm, br: today.br + mm })
  }

  async function go() {
    const [x, y, , r] = points[spot]
    setWorking(true)
    onMoving(true)
    try {
      await actions.go({ point: { x, y, z: height(spot) + (known(spot) ? GAP : GAP_UNKNOWN), r } }, lift)
      onArrive()
    } catch {
      // El aviso ya lo dejó el hook.
    } finally {
      setWorking(false)
      onMoving(false)
    }
  }

  async function take() {
    setWorking(true)
    try {
      const pose = await actions.readPose()
      if (away(pose.x, pose.y) > NEAR) {
        actions.note('La punta ya no está en ese punto. Toca Ir a este punto y vuelve a bajarla.')
        return
      }
      if (spot === 'center') shift(pose.z - height('center'))
      else write({ ...today, [spot]: pose.z }, spot)
      actions.note('Altura tomada. Falta guardar la calibración.')
      setSpot(NEXT[spot])
    } catch {
      // El aviso ya lo dejó el hook.
    } finally {
      setWorking(false)
    }
  }

  const locked = disabled || working
  return (
    <>
      <h2>Altura de la pluma</h2>
      <p>
        {here
          ? 'Baja de 0.1 en 0.1 hasta que la pluma apenas toque el papel. Con portaplumas de resorte, un poco más.'
          : spot === 'center'
            ? 'El centro sube o baja toda la hoja parejo. Úsalo cuando la mesa está bien nivelada.'
            : 'Elige una esquina. El brazo va y se detiene unos milímetros arriba del papel.'}
      </p>
      <div className="calib-heights" role="group" aria-label="Puntos de la hoja">
        {SPOTS.map(({ id, label }) => (
          <button key={id} type="button" className={`is-${id}`} aria-pressed={id === spot} disabled={working} onClick={() => setSpot(id)}>
            <span>{label}</span>
            <b>Z {height(id).toFixed(1)}</b>
            <small>{id === 'center' ? 'mueve las cuatro' : known(id) ? 'medida' : 'calculada'}</small>
          </button>
        ))}
      </div>
      {here && (
        <p className="calib-size">
          {Math.abs(above) < 0.05
            ? 'La punta está en la altura guardada.'
            : `La punta está ${Math.abs(above).toFixed(1)} mm ${above > 0 ? 'arriba' : 'abajo'} de la altura guardada.`}
        </p>
      )}
      <div className="calib-actions">
        <button type="button" className={here ? '' : 'is-main'} disabled={locked} onClick={() => void go()}>
          {here ? 'Volver arriba del punto' : 'Ir a este punto'}
        </button>
        {here ? (
          <button type="button" className="is-main" disabled={locked} onClick={() => void take()}>
            Tomar esta altura
          </button>
        ) : (
          <button type="button" onClick={onNext}>
            {measured ? 'Siguiente' : 'Omitir'}
          </button>
        )}
      </div>
      <div className="calib-links">
        {here && (
          <button type="button" disabled={working} onClick={onNext}>
            Ir a Comprobar
          </button>
        )}
        <button
          type="button"
          title="Si marca muy tenue. No mueve el brazo: cambia la altura de toda la hoja."
          disabled={locked}
          onClick={() => shift(-FINE)}
        >
          Marca tenue: bajar todo 0.1
        </button>
        <button
          type="button"
          title="Si el lápiz arrastra o rompe el papel. No mueve el brazo: cambia la altura de toda la hoja."
          disabled={locked}
          onClick={() => shift(FINE)}
        >
          Arrastra: subir todo 0.1
        </button>
      </div>
    </>
  )
}
