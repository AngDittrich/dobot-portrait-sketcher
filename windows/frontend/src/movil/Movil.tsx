import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { OctagonX } from 'lucide-react'
import { CalibrationSection } from '../components/admin/CalibrationSection'
import { TipPad } from '../components/admin/TipPad'
import { useAdminActions } from '../hooks/useAdminActions'
import type { AdminActions } from '../hooks/useAdminActions'
import { useAdminStatus } from '../hooks/useAdminStatus'
import { useTipMove } from '../hooks/useTipMove'
import { setTransport } from '../lib/api'
import type { AdminStatus } from '../lib/api'
import { forgetDraft } from '../components/admin/boothDraft'
import { LAN1, hoja, hojaSimulada, readHost, writeHost } from './memoria'
import { puente } from './puente'
import { Robot } from './robot'
import { simulado } from './simulado'

const real = new Robot(puente, hoja)
const simulated = new Robot(simulado(), hojaSimulada)

/** Conecta y deja a la pantalla hablando con ese robot. */
async function drive(robot: Robot, host: string): Promise<void> {
  await robot.connect(host)
  forgetDraft()
  setTransport(robot.request)
}

const IP = /^(25[0-5]|2[0-4]\d|1?\d?\d)(\.(25[0-5]|2[0-4]\d|1?\d?\d)){3}$/

/** Control directo del MG400: la app del celular y la de escritorio. */
export function Movil() {
  const [robot, setRobot] = useState<Robot | null>(null)
  // Al esconder la app, lo que falte de un recorrido ya no sale.
  useEffect(() => {
    const onHide = () => {
      if (document.hidden) robot?.interrupt()
    }
    document.addEventListener('visibilitychange', onHide)
    return () => document.removeEventListener('visibilitychange', onHide)
  }, [robot])

  return robot ? (
    <Panel
      name={robot === simulated ? 'Robot simulado' : 'Robot MG400'}
      onLeave={() => {
        setRobot(null)
        robot.disconnect().catch(() => undefined)
      }}
    />
  ) : (
    <Connect onConnected={setRobot} />
  )
}

function Connect({ onConnected }: { onConnected: (robot: Robot) => void }) {
  const [host, setHost] = useState(readHost)
  const [problem, setProblem] = useState('')
  const [waiting, setWaiting] = useState(false)

  async function connect(event: FormEvent) {
    event.preventDefault()
    // El teclado de algunos teléfonos solo ofrece coma.
    const address = host.trim().replaceAll(',', '.')
    if (!IP.test(address)) {
      setProblem(`Escribe la dirección del robot, por ejemplo ${LAN1}.`)
      return
    }
    setProblem('')
    setWaiting(true)
    try {
      await drive(real, address)
      writeHost(address)
      onConnected(real)
    } catch (error) {
      setProblem(error instanceof Error ? error.message : 'el robot no contesta')
    } finally {
      setWaiting(false)
    }
  }

  async function simulate() {
    await drive(simulated, 'simulado')
    onConnected(simulated)
  }

  return (
    <form className="movil-connect" noValidate onSubmit={(event) => void connect(event)}>
      <h1>Conectar con el MG400</h1>
      <p>Este equipo va en la misma red que el robot: el Wi-Fi del router o un cable.</p>
      <label htmlFor="host">Dirección del robot</label>
      <input
        id="host"
        inputMode="decimal"
        autoComplete="off"
        value={host}
        onChange={(event) => setHost(event.target.value)}
      />
      <button disabled={waiting}>{waiting ? 'Conectando…' : 'Conectar'}</button>
      <button type="button" className="movil-simulate" disabled={waiting} onClick={() => void simulate()}>
        Usar sin robot (simulado)
      </button>
      {problem ? (
        <p className="movil-problem" role="alert">
          {problem}
        </p>
      ) : (
        <p>Ten a la mano el paro físico: el de la pantalla no llega si se corta la red.</p>
      )}
    </form>
  )
}

const noop = () => undefined

function Panel({ name, onLeave }: { name: string; onLeave: () => void }) {
  const [notice, setNotice] = useState('')
  const [tab, setTab] = useState<'mover' | 'hoja'>('mover')
  const { status, pollError } = useAdminStatus('', 400)
  const actions = useAdminActions('', { onNotice: setNotice, onExpired: noop })

  function stop() {
    actions
      .send({ action: 'estop' })
      .then(() => setNotice('Paro enviado. Para volver a mover, toca Habilitar.'))
      .catch(() => setNotice('El PARO no llegó al robot. Usa el botón físico.'))
  }

  const alarm = !pollError && status?.alarm_text
  const mood = pollError ? 'offline' : !status ? 'connecting' : alarm ? 'alarm' : 'ready'
  const text = pollError ? 'Sin conexión' : alarm || status?.mode_label || 'Conectando…'
  const strip = pollError ? `${pollError}. Para detener el brazo usa el paro físico.` : notice

  return (
    <div className="admin-page movil">
      <header className={`admin-top is-${mood}`}>
        <span className="admin-top-light" aria-hidden="true" />
        <div className="admin-top-title">
          <h1>{name}</h1>
          <p>{text}</p>
        </div>
        <div className="admin-top-actions">
          <button type="button" className="admin-exit" onClick={onLeave}>
            Salir
          </button>
          <button
            type="button"
            className="admin-estop"
            aria-label="Paro de emergencia"
            // Al tocar, no al soltar: así responde también con otro dedo en una flecha.
            onPointerDown={stop}
            onKeyDown={(event) => {
              if (event.key === 'Enter' || event.key === ' ') stop()
            }}
          >
            <OctagonX size={22} aria-hidden="true" />
            <span>Paro</span>
          </button>
        </div>
      </header>
      <nav className="movil-tabs" aria-label="Secciones">
        <button type="button" aria-current={tab === 'mover' ? 'page' : undefined} onClick={() => setTab('mover')}>
          Mover
        </button>
        <button type="button" aria-current={tab === 'hoja' ? 'page' : undefined} onClick={() => setTab('hoja')}>
          Calibrar la hoja
        </button>
      </nav>
      {strip && (
        <p className="admin-strip" role="status">
          {strip}
        </p>
      )}
      <main className="admin-content">
        {tab === 'mover' ? (
          <Drive status={pollError ? null : status} actions={actions} />
        ) : (
          <CalibrationSection status={status} actions={actions} direct />
        )}
      </main>
    </div>
  )
}

function Drive({ status, actions }: { status: AdminStatus | null; actions: AdminActions }) {
  const [sending, setSending] = useState(false)
  const enabled = status?.mode === 5 || status?.mode === 7
  const tip = useTipMove(actions, { ready: enabled, busy: false })

  async function power(action: 'enable' | 'disable' | 'reset' | 'fix') {
    setSending(true)
    try {
      await actions.send(action === 'fix' ? { action: 'drag', on: false } : { action })
    } catch {
      // El aviso ya lo dejó el hook.
    } finally {
      setSending(false)
    }
  }

  const locked = !status || sending || tip.holding || tip.stepping
  return (
    <div className="calib calib--drive">
      <div className="movil-power">
        {status?.mode === 6 ? (
          <button type="button" className="is-main" disabled={locked} onClick={() => void power('fix')}>
            Fijar el brazo
          </button>
        ) : enabled ? (
          <button type="button" disabled={locked} onClick={() => void power('disable')}>
            Deshabilitar
          </button>
        ) : (
          <button type="button" className="is-main" disabled={locked} onClick={() => void power('enable')}>
            Habilitar
          </button>
        )}
        <button
          type="button"
          title="Vacía las órdenes pendientes si el brazo no obedece."
          disabled={locked}
          onClick={() => void power('reset')}
        >
          Destrabar
        </button>
      </div>
      <TipPad
        pose={status?.pose ?? []}
        size={tip.size}
        onSize={tip.setSize}
        speed={tip.holdSpeed}
        onSpeed={tip.setHoldSpeed}
        onNudge={(axis) => void tip.nudge(axis)}
        onPress={tip.press}
        onRelease={tip.release}
        // Con el botón apretado no se deshabilita: perdería el aviso de soltar.
        disabled={!tip.holding && (!enabled || sending || tip.stepping)}
      />
    </div>
  )
}
