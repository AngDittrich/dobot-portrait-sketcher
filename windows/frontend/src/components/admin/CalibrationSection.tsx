import { useEffect, useRef, useState } from 'react'
import { Check, Loader2 } from 'lucide-react'
import type { AdminStatus, Calibration, CornerPose, SpotId } from '../../lib/api'
import type { AdminActions } from '../../hooks/useAdminActions'
import { ReachMap } from './ReachMap'
import { SheetFigure } from './SheetFigure'
import { SheetPicker } from './SheetPicker'
import { StackCard } from './StackCard'
import { TipPad } from './TipPad'
import type { TipAxis } from './TipPad'
import { emptyXyz, num, readXyz, settingsFrom, sheetOf, useBoothForm, xyzOf } from './boothDraft'
import type { CornerKey, Xyz } from './boothDraft'

/**
 * Enseñar la hoja como guía: una esquina a la vez, comprobar, guardar y
 * registrar la pila. Los controles de la punta no se mueven de su lugar. La
 * conexión y el trazo viven en Configuración.
 */

const STEP_SPEED = 20

type StepId = CornerKey | 'check' | 'stack'
/** Lo que se abre en lugar del dibujo de la hoja. */
type Panel = 'fields' | 'paper' | 'reach' | null

const CORNERS: Record<CornerKey, { label: string; title: string }> = {
  tl: { label: 'Superior izquierda', title: 'Lleva la punta a la esquina superior izquierda' },
  tr: { label: 'Superior derecha', title: 'Lleva la punta a la esquina superior derecha' },
  bl: { label: 'Inferior izquierda', title: 'Lleva la punta a la esquina inferior izquierda' },
  br: { label: 'Inferior derecha', title: 'Lleva la punta a la esquina inferior derecha' },
}

const STEPS: { id: StepId; label: string }[] = [
  { id: 'tl', label: CORNERS.tl.label },
  { id: 'tr', label: CORNERS.tr.label },
  { id: 'bl', label: CORNERS.bl.label },
  { id: 'check', label: 'Comprobar' },
  { id: 'stack', label: 'Pila de hojas' },
]

const NEXT: Record<CornerKey, StepId> = { tl: 'tr', tr: 'bl', bl: 'check', br: 'check' }
const BACK: Record<CornerKey, StepId | null> = { tl: null, tr: 'tl', bl: 'tr', br: 'check' }

export function CalibrationSection({
  status,
  actions,
}: {
  status: AdminStatus | null
  actions: AdminActions
}) {
  const { booth, corners, setCorners, brManual, setBrManual, drafts, setDrafts, patch } = useBoothForm(status)
  const [preview, setPreview] = useState<{ key: string; calibration: Calibration | null; error: string }>({
    key: '',
    calibration: null,
    error: '',
  })
  const [saving, setSaving] = useState(false)
  const [marking, setMarking] = useState(false)
  const [testing, setTesting] = useState(false)
  const [tracing, setTracing] = useState(false)
  const [moving, setMoving] = useState('')
  const [stepping, setStepping] = useState(false)
  const [size, setSize] = useState(1)
  const [chosen, setChosen] = useState<StepId | null>(null)
  const [panel, setPanel] = useState<Panel>(null)
  const steps = useRef<HTMLElement>(null)
  const sentJ4 = useRef<number | null>(null)
  const busy = Boolean(status?.busy)
  const live = status?.pose ?? []
  const liveJ4 = status?.angles?.[3]
  const papers = status?.sheets ?? []
  const robot = booth?.backend === 'mg400'

  const sheet = sheetOf(corners, brManual)
  const margin = Number(booth?.margin_mm ?? 8)
  const previewKey = sheet ? JSON.stringify([sheet, margin]) : ''

  useEffect(() => {
    if (!previewKey || !sheet) return
    let stop = false
    const timer = window.setTimeout(() => {
      actions
        .calibrate(sheet, Number.isFinite(margin) ? margin : 8)
        .then((calibration) => {
          if (!stop) setPreview({ key: previewKey, calibration, error: '' })
        })
        .catch((error: unknown) => {
          if (!stop) {
            setPreview({
              key: previewKey,
              calibration: null,
              error: error instanceof Error ? error.message : 'las esquinas no forman una hoja',
            })
          }
        })
    }, 250)
    return () => {
      stop = true
      window.clearTimeout(timer)
    }
    // sheet y margin ya van dentro de previewKey.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [previewKey, actions])

  const previewReady = preview.key === previewKey
  const calibration = sheet ? preview.calibration : null
  const problems = previewReady ? (calibration?.errors ?? []) : []
  const shapeError = previewReady ? preview.error : ''

  function open(next: StepId) {
    setChosen(next)
    setPanel(null)
    // En teléfono el paso nuevo empieza arriba, no donde quedó el anterior.
    steps.current?.scrollIntoView({ block: 'start' })
  }

  function j4Number(): number | undefined {
    const value = Number(booth?.j4)
    return Number.isFinite(value) ? value : undefined
  }

  async function holdJ4() {
    const value = j4Number()
    if (value === undefined || !robot) return
    const known = sentJ4.current ?? status?.j4_fixed
    if (typeof known === 'number' && Math.abs(known - value) < 0.05) return
    await actions.send({ action: 'j4home', j4: value })
    sentJ4.current = value
  }

  function writeCorner(id: CornerKey, next: Xyz, r: number) {
    if (id === 'br') setBrManual(true)
    setDrafts((state) => ({ ...state, [id]: next }))
    const pose = readXyz(next, r)
    if (!pose) return
    setCorners((state) => ({ ...state, [id]: pose }))
  }

  function editCorner(id: CornerKey, axis: keyof Xyz, value: string) {
    const current = drafts[id] ?? (corners[id] ? xyzOf(corners[id] as CornerPose) : id === 'br' ? brCalculated() : emptyXyz())
    const previous = corners[id]
    writeCorner(id, { ...current, [axis]: value }, previous?.r ?? 0)
  }

  function brCalculated(): Xyz {
    const point = calibration?.points.br
    if (!point) return emptyXyz()
    return { x: num(point[0]), y: num(point[1]), z: num(point[2]) }
  }

  function fieldsOf(id: CornerKey): Xyz {
    if (id === 'br' && !brManual) return brCalculated()
    return drafts[id] ?? emptyXyz()
  }

  async function teach(id: CornerKey) {
    if (!robot || busy) return
    try {
      const label = CORNERS[id].label.toLowerCase()
      const pose = await actions.teachCorner(label)
      writeCorner(id, xyzOf(pose), pose.r)
      open(NEXT[id])
    } catch {
      // El aviso ya lo dejó el hook.
    }
  }

  async function takeJ4() {
    if (!robot || busy) return
    try {
      const pose = await actions.readPose()
      const value = num(pose.j4)
      patch('j4', value)
      await actions.send({ action: 'j4home', j4: pose.j4 })
      sentJ4.current = pose.j4
      actions.note(`J4 de la hoja en ${value}.`)
    } catch {
      // El aviso ya lo dejó el hook.
    }
  }

  async function nudge(axis: TipAxis) {
    if (!robot || busy || stepping) return
    setStepping(true)
    try {
      if (axis.startsWith('J4')) {
        const current = j4Number() ?? -50
        const next = Math.round((current + (axis.endsWith('+') ? size : -size)) * 1000) / 1000
        patch('j4', String(next))
        await actions.send({ action: 'j4home', j4: next })
        sentJ4.current = next
      } else {
        await holdJ4()
        await actions.send({ action: 'step', axis, mm: size, speed: STEP_SPEED })
      }
    } catch {
      // El aviso ya lo dejó el hook.
    } finally {
      setStepping(false)
    }
  }

  function clearBr() {
    setBrManual(false)
    setDrafts((state) => {
      const rest = { ...state }
      delete rest.br
      return rest
    })
    setCorners((state) => {
      const rest = { ...state }
      delete rest.br
      return rest
    })
  }

  async function go(target: SpotId) {
    if (moving || busy || !robot) return
    const lift = Number(booth?.lift_mm ?? 8)
    setMoving(target)
    try {
      await holdJ4()
      await actions.go(target, sheet ?? corners, lift, j4Number())
    } catch {
      // El aviso ya lo dejó el hook.
    } finally {
      setMoving('')
    }
  }

  async function markSheet() {
    if (!booth || marking || saving) return
    setMarking(true)
    try {
      await holdJ4()
      await actions.markSheet(booth.sheet, sheet ?? undefined, Number(booth.lift_mm), j4Number())
    } catch {
      // El aviso ya lo dejó el hook.
    } finally {
      setMarking(false)
    }
  }

  async function tracePerimeter() {
    if (!booth || tracing || busy || saving) return
    setTracing(true)
    try {
      await holdJ4()
      await actions.tracePerimeter(sheet ?? undefined, Number(booth.lift_mm), j4Number())
    } catch {
      // El aviso ya lo dejó el hook.
    } finally {
      setTracing(false)
    }
  }

  async function drawTest() {
    if (!booth || testing || saving || busy) return
    setTesting(true)
    try {
      await holdJ4()
      await actions.drawTest(sheet ?? undefined, Number(booth.lift_mm), Number(booth.margin_mm), j4Number())
    } catch {
      // El aviso ya lo dejó el hook.
    } finally {
      setTesting(false)
    }
  }

  async function saveBooth() {
    if (!booth || saving) return
    setSaving(true)
    try {
      await actions.saveBooth(settingsFrom(booth, corners, brManual))
      open('stack')
    } catch {
      // El aviso ya lo dejó el hook.
    } finally {
      setSaving(false)
    }
  }

  if (!booth) {
    return (
      <div className="admin-section">
        <p className="admin-empty">Leyendo la calibración del robot…</p>
      </div>
    )
  }

  // Sin la respuesta del cálculo todavía no se sabe si la hoja cabe en el alcance.
  const blocked = robot && (!sheet || !previewReady || Boolean(shapeError) || problems.length > 0)
  const armBusy = busy || stepping || Boolean(moving) || tracing || marking || testing
  // Al entrar se abre la primera esquina que falta.
  const missing = (['tl', 'tr', 'bl'] as const).find((id) => !corners[id])
  const step: StepId = chosen ?? missing ?? 'check'
  const corner = step === 'check' || step === 'stack' ? null : step

  function done(id: StepId): boolean {
    if (id === 'check') return Boolean(status?.frame?.corners) && !missing
    if (id === 'stack') return Boolean(status?.stack)
    return Boolean(corners[id])
  }

  function toggle(next: Panel) {
    // Fija el paso: al completar una esquina a mano no debe brincar a la que falta.
    setChosen(step)
    setPanel((value) => (value === next ? null : next))
  }

  function cornerStep(id: CornerKey) {
    const fields = fieldsOf(id)
    const taken = id === 'br' ? brManual : Boolean(corners[id])
    const residual = id === 'br' ? 0 : (calibration?.residuals_mm?.[id] ?? 0)
    const back = BACK[id]
    return (
      <>
        <h2>{CORNERS[id].title}</h2>
        <p>
          {id === 'tl' ? '' : 'Primero sube la punta para no rayar. '}
          Baja hasta tocar el papel y que la pluma se hunda unos 2 mm.
        </p>
        {residual > 0.3 && (
          <p className="calib-warn">
            El rectángulo la mueve {residual.toFixed(1)} mm. Ir a esta esquina va al rectángulo.
          </p>
        )}
        {panel === 'fields' ? (
          <div className="calib-fields">
            {(['x', 'y', 'z'] as const).map((axis) => (
              <label key={axis}>
                {axis.toUpperCase()} (mm)
                <input
                  inputMode="decimal"
                  value={fields[axis]}
                  aria-label={`${axis.toUpperCase()} de ${CORNERS[id].label}`}
                  onChange={(event) => editCorner(id, axis, event.target.value)}
                />
              </label>
            ))}
          </div>
        ) : (
          <SheetFigure corners={corners} brManual={brManual} active={id} calibration={calibration} />
        )}
        <div className="calib-actions">
          {back && (
            <button type="button" onClick={() => open(back)}>
              Atrás
            </button>
          )}
          <button
            type="button"
            className={taken ? '' : 'is-main'}
            disabled={!robot || armBusy}
            onClick={() => void teach(id)}
          >
            {taken ? 'Tomar de nuevo' : 'Tomar esta esquina'}
          </button>
          {taken && (
            <button type="button" className="is-main" onClick={() => open(NEXT[id])}>
              Siguiente
            </button>
          )}
        </div>
        <div className="calib-links">
          <button type="button" aria-expanded={panel === 'fields'} onClick={() => toggle('fields')}>
            {panel === 'fields' ? 'Ver la hoja' : 'Escribir las medidas a mano'}
          </button>
          <button
            type="button"
            disabled={!robot || armBusy || (id === 'br' ? !sheet : !corners[id])}
            onClick={() => void go(id)}
          >
            {moving === id ? 'Yendo…' : 'Ir a esta esquina'}
          </button>
          {id === 'br' && brManual && (
            <button
              type="button"
              onClick={() => {
                clearBr()
                open('check')
              }}
            >
              Calcularla de nuevo
            </button>
          )}
        </div>
      </>
    )
  }

  function checkStep(form: NonNullable<typeof booth>) {
    const paper = calibration?.paper
    const title = !sheet
      ? 'Faltan esquinas por tomar'
      : calibration
        ? `La hoja mide ${Math.round(calibration.width_mm)} × ${Math.round(calibration.height_mm)} mm${
            paper ? `, ${paper.matches ? 'es' : 'parece'} ${paper.label}` : ''
          }`
        : shapeError
          ? 'Las esquinas no forman una hoja'
          : 'Calculando la hoja…'
    return (
      <>
        <h2>{title}</h2>
        <p>
          {sheet
            ? 'Recorre el borde con la pluma arriba. Si coincide con el papel, guarda.'
            : 'Toma o escribe las tres esquinas para ver la hoja.'}
        </p>
        {[shapeError, ...problems].filter(Boolean).map((problem) => (
          <p key={problem} className="calib-error" role="alert">
            {problem}
          </p>
        ))}
        {calibration?.warnings.map((warning) => (
          <p key={warning} className="calib-warn">
            {warning}
          </p>
        ))}
        {panel === 'paper' ? (
          <div className="calib-panel">
            <SheetPicker
              papers={papers}
              selectedId={form.sheet}
              onSelect={(id) => patch('sheet', id)}
              onMark={() => void markSheet()}
              marking={marking}
              markDisabled={busy || saving || !sheet || !robot}
            />
          </div>
        ) : panel === 'reach' ? (
          <div className="calib-reach">
            <ReachMap calibration={calibration} corners={corners} live={live} />
          </div>
        ) : (
          <SheetFigure corners={corners} brManual={brManual} active={null} calibration={calibration} />
        )}
        {calibration && !panel && (
          <p className="calib-size">
            Retrato de {Math.round(calibration.draw_width_mm)} × {Math.round(calibration.draw_height_mm)} mm, con{' '}
            {form.margin_mm} mm de margen.
            {calibration.straighten_deg > 0.05 ? ` Hoja enderezada ${calibration.straighten_deg.toFixed(1)}°.` : ''}
          </p>
        )}
        <div className="calib-actions">
          <button
            type="button"
            disabled={!robot || armBusy || saving || marking || tracing || !sheet}
            onClick={() => void tracePerimeter()}
          >
            {tracing ? 'Recorriendo…' : 'Recorrer el borde'}
          </button>
          <button
            type="button"
            title="Escribe SYSCOM en el centro de la hoja, con la pluma abajo."
            disabled={!robot || armBusy || saving || testing || marking || !sheet}
            onClick={() => void drawTest()}
          >
            {testing || busy ? 'Dibujando…' : 'Dibujar prueba'}
          </button>
          <button type="button" className="is-main" disabled={armBusy || saving || blocked} onClick={() => void saveBooth()}>
            {saving && <Loader2 size={18} className="admin-spin" aria-hidden="true" />}
            {saving ? 'Guardando…' : 'Guardar calibración'}
          </button>
        </div>
        <div className="calib-links">
          <button type="button" disabled={!robot || !sheet || armBusy} onClick={() => void go('center')}>
            {moving === 'center' ? 'Yendo…' : 'Ir al centro'}
          </button>
          {papers.length > 0 && (
            <button type="button" aria-expanded={panel === 'paper'} onClick={() => toggle('paper')}>
              {panel === 'paper' ? 'Ver la hoja' : 'Cambiar tamaño de hoja'}
            </button>
          )}
          <button type="button" aria-expanded={panel === 'reach'} onClick={() => toggle('reach')}>
            {panel === 'reach' ? 'Ver la hoja' : 'Ver alcance del brazo'}
          </button>
          <button type="button" disabled={!sheet} onClick={() => open('br')}>
            Corregir la cuarta esquina
          </button>
        </div>
      </>
    )
  }

  return (
    <div className="calib">
      <nav ref={steps} className="calib-steps" aria-label="Pasos de la calibración">
        {STEPS.map(({ id, label }, index) => {
          const on = id === step || (id === 'check' && step === 'br')
          return (
            <button
              key={id}
              type="button"
              className={on ? 'is-on' : ''}
              aria-current={on ? 'step' : undefined}
              aria-label={`${index + 1}. ${label}${done(id) ? ', listo' : ''}`}
              onClick={() => open(id)}
            >
              {done(id) ? <Check size={17} aria-hidden="true" /> : <b>{index + 1}</b>}
              <span>{label}</span>
            </button>
          )
        })}
      </nav>
      <div className="calib-work">
        {!robot && (
          <p className="calib-warn">
            El robot es simulado: aquí no se mueve el brazo. Puedes escribir las medidas a mano para ver la guía.
          </p>
        )}
        {corner ? cornerStep(corner) : step === 'check' ? checkStep(booth) : <StackCard status={status} actions={actions} />}
      </div>
      <TipPad
        pose={live}
        angle={liveJ4}
        size={size}
        onSize={setSize}
        j4={booth.j4}
        onJ4={(value) => patch('j4', value)}
        onJ4Done={() => void holdJ4().catch(() => undefined)}
        onTakeJ4={() => void takeJ4()}
        onNudge={(axis) => void nudge(axis)}
        locked={!robot}
        disabled={!robot || armBusy}
      />
    </div>
  )
}
