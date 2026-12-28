import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { Check, Loader2 } from 'lucide-react'
import type { AdminStatus, Calibration, CornerId } from '../../lib/api'
import type { AdminActions } from '../../hooks/useAdminActions'
import { ReachMap } from './ReachMap'
import { HeightStep } from './HeightStep'
import { SheetFigure } from './SheetFigure'
import { StackCard } from './StackCard'
import { TipPad } from './TipPad'
import { useTipMove } from '../../hooks/useTipMove'
import { CORNER_IDS, emptyXyz, readXyz, settingsFrom, sheetOf, useBoothForm, xyzOf } from './boothDraft'
import type { BoothForm, Xyz } from './boothDraft'

/**
 * Enseñar la hoja como guía: tres esquinas, altura, comprobar, guardar y
 * registrar la pila. La cuarta esquina se calcula. Los controles de la punta no
 * se mueven de su lugar. La conexión vive en Configuración.
 */

type StepId = CornerId | 'height' | 'check' | 'stack'
/** Lo que se abre en lugar del dibujo de la hoja. */
type Panel = 'fields' | 'reach' | null

const CORNERS: Record<CornerId, { label: string; title: string }> = {
  tl: { label: 'Superior izquierda', title: 'Lleva la punta a la esquina superior izquierda' },
  tr: { label: 'Superior derecha', title: 'Lleva la punta a la esquina superior derecha' },
  bl: { label: 'Inferior izquierda', title: 'Lleva la punta a la esquina inferior izquierda' },
}

const STEPS: { id: StepId; label: string }[] = [
  { id: 'tl', label: CORNERS.tl.label },
  { id: 'tr', label: CORNERS.tr.label },
  { id: 'bl', label: CORNERS.bl.label },
  { id: 'height', label: 'Altura' },
  { id: 'check', label: 'Comprobar' },
  { id: 'stack', label: 'Pila de hojas' },
]

/** Modo del MG400 con los motores sueltos, para llevarlo con la mano. */
const LOOSE = 6
const ENABLED = 5

const NEXT: Record<CornerId, StepId> = { tl: 'tr', tr: 'bl', bl: 'height' }
const BACK: Record<CornerId, StepId | null> = { tl: null, tr: 'tl', bl: 'tr' }

/** Mismos límites que `parse_booth` en el backend. */
const LIMITS = [
  ['lift_mm', 'Subir pluma', 2, 40],
  ['margin_mm', 'Margen', 0, 40],
  ['speed_factor', 'Velocidad', 1, 100],
  ['cp_draw', 'Suavizado', 0, 100],
] as const

function settingProblem(form: BoothForm): string {
  for (const [key, label, low, high] of LIMITS) {
    const value = Number(form[key])
    const whole = key === 'lift_mm' || key === 'margin_mm' || Number.isInteger(value)
    if (form[key].trim() === '' || !(value >= low && value <= high) || !whole) {
      return `${label} va de ${low} a ${high}${whole ? '' : ', sin decimales'}.`
    }
  }
  return ''
}

export function CalibrationSection({
  status,
  actions,
  direct = false,
}: {
  status: AdminStatus | null
  actions: AdminActions
  /** En la app directa no se dibuja: sobran la pila, la prueba y sus ajustes. */
  direct?: boolean
}) {
  const { booth, corners, setCorners, drafts, setDrafts, patch } = useBoothForm(status)
  const [preview, setPreview] = useState<{ key: string; calibration: Calibration | null; error: string }>({
    key: '',
    calibration: null,
    error: '',
  })
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)
  const [tracing, setTracing] = useState(false)
  const [moving, setMoving] = useState('')
  const [switching, setSwitching] = useState(false)
  const [chosen, setChosen] = useState<StepId | null>(null)
  const [panel, setPanel] = useState<Panel>(null)
  const steps = useRef<HTMLElement>(null)
  const busy = Boolean(status?.busy)
  const live = status?.pose ?? []
  const papers = status?.sheets ?? []
  const robot = booth?.backend === 'mg400'
  const { size, setSize, holdSpeed, setHoldSpeed, stepping, holding, nudge, press, release } = useTipMove(actions, {
    ready: robot,
    busy,
  })

  // Al entrar se abre la primera esquina que falta.
  const missing = CORNER_IDS.find((id) => !corners[id])
  const step: StepId = chosen ?? missing ?? 'check'
  const corner = CORNER_IDS.find((id) => id === step) ?? null
  const mode = status?.mode
  const loose = mode === LOOSE

  const sheet = sheetOf(corners, booth?.sheet ?? '')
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

  function writeCorner(id: CornerId, next: Xyz, r: number) {
    setDrafts((state) => ({ ...state, [id]: next }))
    const pose = readXyz(next, r)
    if (!pose) return
    // Con otra esquina, la altura medida de la cuarta ya no cae en su lugar.
    setCorners((state) => ({ ...state, [id]: pose, br_z: undefined }))
  }

  function editCorner(id: CornerId, axis: keyof Xyz, value: string) {
    writeCorner(id, { ...(drafts[id] ?? emptyXyz()), [axis]: value }, corners[id]?.r ?? 0)
  }

  async function teach(id: CornerId) {
    if (!robot || busy) return
    try {
      const label = CORNERS[id].label.toLowerCase()
      const pose = await actions.teachCorner(label)
      writeCorner(id, xyzOf(pose), pose.r)
      // Con la mano también se gira la muñeca, y una pluma descentrada cae en otro lado.
      const turned = Math.abs(pose.j4 - (Number(booth?.j4) || -50))
      if (turned > 3) {
        actions.note(
          `Esquina ${label} tomada, pero la muñeca quedó girada ${Math.round(turned)}°. ` +
            'Vuelve a ella con Ir a esta esquina y, si la pluma no cae justo, corrígela con las flechas.',
        )
      }
      open(NEXT[id])
    } catch {
      // El aviso ya lo dejó el hook.
    }
  }

  async function go(target: CornerId | 'center') {
    if (moving || busy || !robot || !booth) return
    const point = target === 'center' ? undefined : corners[target]
    // Con la hoja completa se usa su plano, que ya descuenta las hojas gastadas.
    const spot = sheet && calibration ? { corner: target, corners: sheet } : point && { point }
    if (!spot) return
    setMoving(target)
    try {
      await actions.go(spot, Number(booth.lift_mm))
    } catch {
      // El aviso ya lo dejó el hook.
    } finally {
      setMoving('')
    }
  }

  async function tracePerimeter() {
    if (!booth || !sheet || tracing || busy || saving) return
    setTracing(true)
    try {
      await actions.tracePerimeter(sheet, Number(booth.lift_mm))
    } catch {
      // El aviso ya lo dejó el hook.
    } finally {
      setTracing(false)
    }
  }

  async function drawTest() {
    if (!booth || !sheet || testing || saving || busy) return
    setTesting(true)
    try {
      await actions.drawTest(sheet, {
        lift_mm: Number(booth.lift_mm),
        margin_mm: Number(booth.margin_mm),
        speed_factor: Number(booth.speed_factor),
        cp_draw: Number(booth.cp_draw),
      })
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
      await actions.saveBooth(settingsFrom(booth, corners, status?.frame?.corners))
      if (direct) actions.note('Calibración guardada en este equipo.')
      else open('stack')
    } catch {
      // El aviso ya lo dejó el hook.
    } finally {
      setSaving(false)
    }
  }

  /** Se pidió fijar el brazo sin tomar la esquina. */
  const skipTake = useRef(false)

  /** Suelta o fija los motores, igual que el botón del antebrazo. */
  async function letGo(on: boolean, take = true) {
    skipTake.current = !take
    setSwitching(true)
    try {
      await actions.send({ action: 'drag', on })
    } catch {
      skipTake.current = false
      // El aviso ya lo dejó el hook.
    } finally {
      setSwitching(false)
    }
  }

  // Al fijar el brazo que se llevó con la mano, la esquina se toma sola.
  const wasLoose = useRef(false)
  const onFixed = useEffectEvent(() => {
    if (corner) void teach(corner)
  })
  useEffect(() => {
    if (mode === LOOSE) wasLoose.current = true
    // Una alarma o un paro a medio camino no cuentan como haber llegado.
    else if (mode !== ENABLED && mode !== 7) wasLoose.current = skipTake.current = false
    // La PC endereza la muñeca al fijar: se espera a que termine la orden.
    if (mode !== ENABLED || switching || !wasLoose.current) return
    if (skipTake.current) {
      wasLoose.current = skipTake.current = false
      return
    }
    // El freno tarda un instante en dejar quieta la punta.
    const timer = window.setTimeout(() => {
      wasLoose.current = false
      onFixed()
    }, 300)
    return () => window.clearTimeout(timer)
  }, [mode, switching])

  if (!booth) {
    return (
      <div className="admin-section">
        <p className="admin-empty">Leyendo la calibración del robot…</p>
      </div>
    )
  }

  // Sin la respuesta del cálculo todavía no se sabe si la hoja cabe en el alcance.
  const blocked = robot && (!sheet || !previewReady || Boolean(shapeError) || problems.length > 0)
  const armBusy = busy || loose || stepping || holding || Boolean(moving) || tracing || testing
  const wrong = settingProblem(booth)
  const paper = papers.find((item) => item.id === booth.sheet)

  function done(id: StepId): boolean {
    if (id === 'check') return Boolean(status?.frame?.corners) && !missing
    if (id === 'height') return corners.br_z != null
    if (id === 'stack') return Boolean(status?.stack)
    return Boolean(corners[id])
  }

  function toggle(next: Panel) {
    // Fija el paso: al completar una esquina a mano no debe brincar a la que falta.
    setChosen(step)
    setPanel((value) => (value === next ? null : next))
  }

  /** Las esquinas dan la medida; el tamaño elegido sirve para revisarla. */
  function sheetSize(form: BoothForm) {
    return (
      <div className="calib-papers" role="group" aria-label="Tamaño de la hoja">
        <span aria-hidden="true">Hoja</span>
        {papers.map((item) => (
          <button
            key={item.id}
            type="button"
            aria-pressed={item.id === form.sheet}
            disabled={!item.fits}
            title={item.reason || `${item.width_mm} × ${item.height_mm} mm, acostada`}
            onClick={() => patch('sheet', item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>
    )
  }

  function cornerStep(id: CornerId, form: BoothForm) {
    const fields = drafts[id] ?? emptyXyz()
    const taken = Boolean(corners[id])
    const back = BACK[id]
    return (
      <>
        <h2>{CORNERS[id].title}</h2>
        {loose ? (
          <p className="calib-warn">
            Sostén el brazo: está suelto. Lleva la pluma a la esquina y aprieta otra vez su botón. La esquina se toma sola.
          </p>
        ) : (
          <p>
            Con la mano: deja apretado el botón del antebrazo hasta que se suelte. O con las flechas. Con portaplumas de
            resorte, húndela unos 2 mm; sin resorte, que apenas toque.
          </p>
        )}
        <p>Ponte como se va a ver el dibujo: arriba e izquierda son los tuyos. La hoja puede estar girada.</p>
        {sheetSize(form)}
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
          <SheetFigure corners={corners} paper={paper} active={id} calibration={calibration} />
        )}
        <div className="calib-actions">
          {back && (
            <button type="button" onClick={() => open(back)}>
              Atrás
            </button>
          )}
          {loose ? (
            <button type="button" className="is-main" disabled={switching} onClick={() => void letGo(false)}>
              Fijar y tomar la esquina
            </button>
          ) : (
            <button
              type="button"
              className={taken ? '' : 'is-main'}
              disabled={!robot || armBusy}
              onClick={() => void teach(id)}
            >
              {taken ? 'Tomar de nuevo' : 'Tomar esta esquina'}
            </button>
          )}
          {taken && !loose && (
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
            disabled={!robot || armBusy || Boolean(wrong) || !corners[id]}
            onClick={() => void go(id)}
          >
            {moving === id ? 'Yendo…' : 'Ir a esta esquina'}
          </button>
          {loose ? (
            <button type="button" disabled={switching} onClick={() => void letGo(false, false)}>
              Fijar sin tomar la esquina
            </button>
          ) : (
            <button
              type="button"
              title="Hace lo mismo que el botón del antebrazo. Sostén el brazo antes: puede bajar o subir despacio."
              disabled={!robot || armBusy || switching || mode !== ENABLED}
              onClick={() => void letGo(true)}
            >
              Soltar el brazo (sostenlo)
            </button>
          )}
        </div>
      </>
    )
  }

  function checkStep(form: BoothForm) {
    const title = !sheet
      ? 'Faltan esquinas por tomar'
      : calibration
        ? `Hoja ${calibration.paper?.label ?? ''} de ${Math.round(calibration.width_mm)} × ${Math.round(calibration.height_mm)} mm`
        : shapeError
          ? 'Las esquinas no coinciden con la hoja'
          : 'Calculando la hoja…'
    return (
      <>
        <h2>{title}</h2>
        <p>
          {sheet
            ? 'Recorre el borde con la pluma arriba. Si coincide con el papel, guarda.'
            : 'Toma o escribe las tres esquinas para ver la hoja.'}
        </p>
        {sheetSize(form)}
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
        {panel === 'reach' ? (
          <div className="calib-reach">
            <ReachMap calibration={calibration} corners={corners} live={live} />
          </div>
        ) : (
          <SheetFigure corners={corners} paper={paper} active={null} calibration={calibration} />
        )}
        {calibration && !panel && (
          <p className="calib-size">
            Las tres esquinas forman {calibration.raw_angle_deg.toFixed(1)}°. Mientras más cerca de 90°, mejor quedaron tomadas.
          </p>
        )}
        {calibration && !panel && !direct && (
          <p className="calib-size">
            Retrato de {Math.round(calibration.draw_width_mm)} × {Math.round(calibration.draw_height_mm)} mm, con{' '}
            {form.margin_mm} mm de margen.
            {Math.abs(calibration.tilt_deg) >= 0.5 ? ` Hoja girada ${Math.abs(calibration.tilt_deg).toFixed(1)}°.` : ''}
          </p>
        )}
        <div className="calib-actions">
          <button
            type="button"
            disabled={!robot || armBusy || saving || blocked || Boolean(wrong)}
            onClick={() => void tracePerimeter()}
          >
            {tracing ? 'Recorriendo…' : 'Recorrer el borde'}
          </button>
          {!direct && (
            <button
              type="button"
              title="Escribe SYSCOM en el centro de la hoja, con la pluma abajo."
              disabled={!robot || armBusy || saving || blocked || Boolean(wrong)}
              onClick={() => void drawTest()}
            >
              {testing || busy ? 'Dibujando…' : 'Dibujar prueba'}
            </button>
          )}
          <button type="button" className="is-main" disabled={armBusy || saving || blocked || Boolean(wrong)} onClick={() => void saveBooth()}>
            {saving && <Loader2 size={18} className="admin-spin" aria-hidden="true" />}
            {saving ? 'Guardando…' : 'Guardar calibración'}
          </button>
        </div>
        <div className="calib-links">
          <button type="button" disabled={!robot || !calibration || armBusy || Boolean(wrong)} onClick={() => void go('center')}>
            {moving === 'center' ? 'Yendo…' : 'Ir al centro'}
          </button>
          <button type="button" aria-expanded={panel === 'reach'} onClick={() => toggle('reach')}>
            {panel === 'reach' ? 'Ver la hoja' : 'Ver alcance del brazo'}
          </button>
        </div>
      </>
    )
  }

  return (
    <div className="calib">
      <nav ref={steps} className="calib-steps" aria-label="Pasos de la calibración">
        {STEPS.filter(({ id }) => !direct || id !== 'stack').map(({ id, label }, index) => {
          const on = id === step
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
        {loose && !corner && (
          <p className="calib-warn">El brazo está suelto. Sostenlo y aprieta su botón para fijarlo.</p>
        )}
        {wrong && (
          <p className="calib-error" role="alert">
            {wrong}
          </p>
        )}
        {corner ? (
          cornerStep(corner, booth)
        ) : step === 'height' ? (
          <HeightStep
            corners={corners}
            sheet={sheet}
            calibration={!shapeError && problems.length === 0 ? calibration : null}
            status={status}
            actions={actions}
            lift={Number(booth.lift_mm)}
            disabled={!robot || armBusy || saving || !previewReady || Boolean(wrong)}
            onHeights={(next) => {
              setCorners(next)
              setDrafts((state) => ({
                ...state,
                ...(next.tl && { tl: xyzOf(next.tl) }),
                ...(next.tr && { tr: xyzOf(next.tr) }),
                ...(next.bl && { bl: xyzOf(next.bl) }),
              }))
            }}
            onMoving={(on) => setMoving(on ? 'height' : '')}
            onArrive={() => setSize(0.1)}
            onNext={() => open('check')}
          />
        ) : step === 'check' ? checkStep(booth) : <StackCard status={status} actions={actions} />}
      </div>
      <TipPad
        pose={live}
        size={size}
        onSize={setSize}
        speed={holdSpeed}
        onSpeed={setHoldSpeed}
        settings={booth}
        settingKeys={direct ? ['lift_mm'] : undefined}
        onSetting={patch}
        onNudge={(axis) => void nudge(axis)}
        onPress={press}
        onRelease={release}
        // Con el botón apretado no se deshabilita: perdería el aviso de soltar.
        disabled={!robot || (armBusy && !holding)}
      />
    </div>
  )
}
