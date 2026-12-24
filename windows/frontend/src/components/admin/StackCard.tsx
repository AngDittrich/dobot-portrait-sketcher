import { useState } from 'react'
import { Crosshair, Layers } from 'lucide-react'
import type { AdminStatus, StackCommand } from '../../lib/api'
import type { AdminActions } from '../../hooks/useAdminActions'

/**
 * Pila de hojas: cada retrato se lleva una y el dibujo baja ese grueso. Se
 * registra una vez, con las esquinas tomadas sobre la hoja de arriba.
 */
export function StackCard({ status, actions }: { status: AdminStatus | null; actions: AdminActions }) {
  const stack = status?.stack ?? null
  const [sheets, setSheets] = useState('')
  const [height, setHeight] = useState('')
  const [sending, setSending] = useState(false)
  const [editing, setEditing] = useState(false)
  const blocked = sending || Boolean(status?.busy) || !status
  const count = Number(sheets)
  const tall = Number(height.replace(',', '.'))
  const each = count > 0 && tall > 0 ? tall / count : null
  const setup = !stack || editing

  async function run(command: StackCommand, done: string) {
    if (blocked) return
    setSending(true)
    try {
      await actions.stack(command, done)
      setSheets('')
      setHeight('')
      setEditing(false)
    } catch {
      // El aviso ya lo dejó el hook.
    } finally {
      setSending(false)
    }
  }

  return (
    <section className="admin-card admin-card--wide admin-stack">
      <header className="admin-tile-head">
        <span className="admin-tile-icon" aria-hidden="true">
          <Layers size={18} />
        </span>
        <div>
          <h3>Pila de hojas</h3>
          <p>Cada retrato se lleva una hoja y el lápiz baja ese grueso.</p>
        </div>
      </header>

      {status?.stack_error && <p className="admin-alert">{status.stack_error}</p>}

      {stack && (
        <>
          <p className="admin-calib-size">
            {stack.left} {stack.left === 1 ? 'hoja' : 'hojas'}
            <span>
              {stack.sheet_mm.toFixed(3)} mm cada una,{' '}
              {stack.drop_mm < 0
                ? `${Math.abs(stack.drop_mm).toFixed(1)} mm arriba de las esquinas`
                : `${stack.drop_mm.toFixed(1)} mm abajo de las esquinas`}
            </span>
          </p>
          {stack.low && (
            <p className="admin-alert">{stack.left === 0 ? 'No quedan hojas. La cabina no dibuja.' : 'Quedan pocas hojas.'}</p>
          )}
          <div className="admin-card-actions">
            <button
              type="button"
              className="admin-press"
              disabled={blocked || stack.left === 0}
              onClick={() => void run({ action: 'adjust', delta: -1 }, 'Una hoja menos.')}
            >
              Falta una hoja
            </button>
            <button
              type="button"
              className="admin-press"
              disabled={blocked}
              onClick={() => void run({ action: 'adjust', delta: 1 }, 'Una hoja más.')}
            >
              Sobra una hoja
            </button>
            <button
              type="button"
              className="admin-press"
              disabled={blocked || !status?.connected}
              title="Con la punta tocando la hoja de arriba, después de unas 15 hojas o más."
              onClick={() => void run({ action: 'measure' }, 'Grueso corregido con la punta.')}
            >
              <Crosshair size={16} aria-hidden="true" />
              Medir con la punta
            </button>
            <button type="button" className="admin-press" disabled={blocked} onClick={() => setEditing((value) => !value)}>
              {editing ? 'Volver' : 'Cambió el papel'}
            </button>
          </div>
        </>
      )}

      <div className="admin-j4-field" style={{ marginTop: '0.8rem' }}>
        <label>
          <span className="admin-field-name">{setup ? 'Hojas en la pila' : 'Total de hojas ahora'}</span>
          <input inputMode="numeric" value={sheets} onChange={(event) => setSheets(event.target.value.replace(/\D/g, ''))} />
        </label>
        {setup && (
          <label>
            <span className="admin-field-name">Alto de la pila (mm)</span>
            <input inputMode="decimal" value={height} onChange={(event) => setHeight(event.target.value)} />
          </label>
        )}
        <button
          type="button"
          className="admin-press"
          disabled={blocked || !(count > 0) || (setup && each === null)}
          onClick={() =>
            void run(
              setup ? { action: 'start', sheets: count, height_mm: tall } : { action: 'refill', sheets: count },
              setup ? 'Pila registrada.' : 'Hojas nuevas registradas. Las esquinas siguen valiendo.',
            )
          }
        >
          {setup ? 'Registrar pila' : 'Puse hojas nuevas'}
        </button>
      </div>
      <p className="admin-card-note">
        {setup
          ? `Primero toma y guarda las tres esquinas sobre la hoja de arriba. Luego mide la pila completa con vernier.${
              each === null ? '' : ` Sale a ${each.toFixed(3)} mm por hoja.`
            }`
          : 'Escribe el total de hojas que hay ahora, no solo las que agregaste.'}
      </p>
      {stack && editing && (
        <button type="button" className="admin-text-btn" disabled={blocked} onClick={() => void run({ action: 'off' }, 'La altura ya no baja con las hojas.')}>
          Dejar de contar hojas
        </button>
      )}
    </section>
  )
}
