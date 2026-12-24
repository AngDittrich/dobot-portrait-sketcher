import { useEffect, useRef, useState } from 'react'
import { cancelActiveJob, getJob, postJob, postSketch } from '../../lib/api'
import type { AdminStatus, SketchResponse } from '../../lib/api'
import { SwipeCards } from '../SwipeCards'

const ACCEPT = ['image/jpeg', 'image/png', 'image/webp']

type Side = 'sin' | 'con'

interface Result {
  loading: boolean
  sketch: SketchResponse | null
  error: string
}

const EMPTY: Result = { loading: false, sketch: null, error: '' }
const LOADING: Result = { loading: true, sketch: null, error: '' }
const TITLES: Record<Side, string> = { sin: 'Sin IA', con: 'Con IA' }
/** Orden de las tarjetas: foto, sin IA, con IA. */
const CARD_OF: Record<Side, number> = { sin: 1, con: 2 }

function readFile(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result ?? ''))
    reader.onerror = () => reject(new Error('no se pudo leer el archivo'))
    reader.readAsDataURL(file)
  })
}

function secondsOf(sketch: SketchResponse): number | null {
  const value = Number(sketch.stats.est_total_seconds)
  return Number.isFinite(value) ? value : null
}

function messageOf(reason: unknown, fallback: string): string {
  return reason instanceof Error ? reason.message : fallback
}

/** El motivo del servidor, en palabras de quien opera la cabina. */
function whyNoAi(reason = ''): string {
  if (reason.includes('ningún proveedor')) return 'La IA no entró: falta la clave de OpenRouter.'
  if (reason.includes('HTTP 401')) return 'La IA no entró: OpenRouter no reconoce la clave.'
  if (reason.includes('HTTP 402')) return 'La IA no entró: la cuenta de OpenRouter no tiene saldo.'
  if (reason.includes('sin respuesta')) return 'La IA no entró: no contestó a tiempo. Revisa el internet.'
  return `La IA no entró. ${reason}`.trim()
}

/** Compara la misma foto sin IA y con IA. Solo mueve el brazo con el dibujo que se elija. */
export function DrawSection({ status }: { status: AdminStatus | null }) {
  const fileRef = useRef<HTMLInputElement | null>(null)
  const aiFileRef = useRef<HTMLInputElement | null>(null)
  const [fileName, setFileName] = useState('')
  const [image, setImage] = useState<string | null>(null)
  /** Ancho entre alto de la foto. Los dos dibujos se enseñan en ese mismo marco. */
  const [ratio, setRatio] = useState<number | undefined>(undefined)
  const [results, setResults] = useState<Record<Side, Result>>({ sin: EMPTY, con: EMPTY })
  const [drawing, setDrawing] = useState<Side | null>(null)
  const [card, setCard] = useState(0)
  const [error, setError] = useState('')
  const [jobId, setJobId] = useState<string | null>(null)
  const [progress, setProgress] = useState(0)
  const [jobStatus, setJobStatus] = useState<'drawing' | 'done' | 'error' | 'cancelled' | null>(null)
  const [cancelling, setCancelling] = useState(false)

  const busy = Boolean(status?.busy) || jobStatus === 'drawing'
  const preparing = results.sin.loading || results.con.loading

  useEffect(() => {
    if (!jobId || jobStatus === 'done' || jobStatus === 'error' || jobStatus === 'cancelled') return
    let stop = false
    const tick = async () => {
      try {
        const job = await getJob(jobId)
        if (stop) return
        setProgress(job.progress)
        if (job.status === 'error' && job.error === 'cancelado') {
          setJobStatus('cancelled')
          return
        }
        if (job.status === 'done' || job.status === 'error') {
          setJobStatus(job.status)
          if (job.error) setError(job.error)
        }
      } catch (reason) {
        if (!stop) setError(reason instanceof Error ? reason.message : 'se perdió el trabajo')
      }
    }
    void tick()
    const timer = window.setInterval(() => void tick(), 1000)
    return () => {
      stop = true
      window.clearInterval(timer)
    }
  }, [jobId, jobStatus])

  function put(side: Side, result: Result) {
    setResults((current) => ({ ...current, [side]: result }))
  }

  function clearJob() {
    setError('')
    setDrawing(null)
    setJobId(null)
    setJobStatus(null)
    setProgress(0)
  }

  async function load(file: File | undefined): Promise<string | null> {
    if (!file) return null
    if (!ACCEPT.includes(file.type)) {
      setError('Usa un jpg, png o webp.')
      return null
    }
    clearJob()
    try {
      return await readFile(file)
    } catch (reason) {
      setError(messageOf(reason, 'no se pudo leer el archivo'))
      return null
    }
  }

  async function choose(file: File | undefined) {
    const data = await load(file)
    if (!data) return
    setFileName(file?.name ?? '')
    setImage(data)
    setCard(0)
    setResults({ sin: EMPTY, con: EMPTY })
  }

  async function compare() {
    if (!image || preparing) return
    clearJob()
    setResults({ sin: LOADING, con: LOADING })
    setCard(CARD_OF.sin)
    const run = async (side: Side) => {
      try {
        const sketch = await postSketch(image, [], 'retrato', 'photo', false, side === 'con')
        const ai = sketch.stats.ai
        // Si la IA falla, el servidor devuelve el dibujo de respaldo. Aquí no
        // se enseña como si fuera de la IA: se dice por qué no entró.
        if (side === 'con' && (!ai || ai.provider === 'xdog')) {
          put(side, { ...EMPTY, error: whyNoAi(ai?.fallback_reason) })
          return
        }
        put(side, { ...EMPTY, sketch })
      } catch (reason) {
        put(side, { ...EMPTY, error: messageOf(reason, 'no se pudo preparar el dibujo') })
      }
    }
    await Promise.all([run('sin'), run('con')])
  }

  /** Un dibujo de líneas que ya hizo otra IA (Gemini, ChatGPT) entra directo a trazos. */
  async function loadAiDrawing(file: File | undefined) {
    const data = await load(file)
    if (!data) return
    put('con', LOADING)
    setCard(CARD_OF.con)
    try {
      put('con', { ...EMPTY, sketch: await postSketch(data, [], 'retrato', 'ink', false, true, ratio) })
    } catch (reason) {
      put('con', { ...EMPTY, error: messageOf(reason, 'no se pudo preparar el dibujo') })
    }
  }

  async function draw(side: Side) {
    const sketch = results[side].sketch
    if (!sketch || busy) return
    clearJob()
    setCancelling(false)
    try {
      const job = await postJob(sketch.id)
      setDrawing(side)
      setJobId(job.job_id)
      setJobStatus('drawing')
    } catch (reason) {
      setError(messageOf(reason, 'el robot no arrancó'))
    }
  }

  async function cancel() {
    setCancelling(true)
    setError('')
    try {
      const result = await cancelActiveJob()
      if (!result.cancelled) {
        setCancelling(false)
        setError('No hay un dibujo en curso.')
        return
      }
      setJobStatus('cancelled')
    } catch (reason) {
      setCancelling(false)
      setError(reason instanceof Error ? reason.message : 'no se pudo cancelar')
    }
  }

  const percent = Math.round(Math.min(1, Math.max(0, progress)) * 100)

  const frame = ratio ? { aspectRatio: ratio, width: `min(100%, calc(46vh * ${ratio}))` } : undefined

  function panel(side: Side) {
    const { loading, sketch, error: problem } = results[side]
    const estimate = sketch ? secondsOf(sketch) : null
    return (
      <>
        {sketch ? (
          <>
            <img
              src={sketch.image}
              alt={`Dibujo ${TITLES[side].toLowerCase()}`}
              draggable={false}
              style={frame}
            />
            <p className="admin-card-note">
              {`${sketch.strokes.length} trazos`}
              {estimate !== null ? ` · ${Math.round(estimate)} s` : ''}
            </p>
            <button type="button" className="admin-press" disabled={busy} onClick={() => void draw(side)}>
              {jobStatus === 'drawing' && drawing === side ? `Dibujando ${percent}%` : 'Dibujar este'}
            </button>
          </>
        ) : (
          <p className="admin-empty">
            {loading ? 'Preparando…' : problem || 'Aquí aparece el dibujo.'}
          </p>
        )}
        {side === 'con' && !loading && !sketch && problem && (
          <button type="button" className="admin-press" disabled={busy} onClick={() => aiFileRef.current?.click()}>
            Subir dibujo hecho con IA
          </button>
        )}
      </>
    )
  }

  return (
    <div className="admin-section admin-draw">
      <section className="admin-card">
        <input
          ref={fileRef}
          className="admin-draw-file"
          type="file"
          accept={ACCEPT.join(',')}
          onChange={(event) => {
            void choose(event.target.files?.[0])
            event.target.value = ''
          }}
        />
        <input
          ref={aiFileRef}
          className="admin-draw-file"
          type="file"
          accept={ACCEPT.join(',')}
          onChange={(event) => {
            void loadAiDrawing(event.target.files?.[0])
            event.target.value = ''
          }}
        />
        <div className="admin-draw-actions">
          <button
            type="button"
            className="admin-press"
            disabled={preparing || busy}
            onClick={() => fileRef.current?.click()}
          >
            Elegir foto
          </button>
          <button
            type="button"
            className="admin-press"
            disabled={!image || preparing || busy}
            onClick={() => void compare()}
          >
            {preparing ? 'Preparando…' : 'Comparar'}
          </button>
          {busy && (
            <button type="button" className="admin-press" disabled={cancelling} onClick={() => void cancel()}>
              {cancelling ? 'Levantando el lápiz…' : 'Cancelar'}
            </button>
          )}
        </div>
        {fileName && <p className="admin-card-note">{fileName}</p>}
        {jobStatus === 'drawing' && (
          <span className="admin-progress" aria-hidden="true">
            <i style={{ width: `${percent}%` }} />
          </span>
        )}
        {jobStatus === 'done' && <p className="admin-card-note">Terminado en el papel.</p>}
        {jobStatus === 'cancelled' && !busy && (
          <p className="admin-card-note">Cancelado. El lápiz quedó arriba.</p>
        )}
        {error && <p className="admin-empty">{error}</p>}
      </section>

      <SwipeCards
        index={card}
        onChange={setCard}
        cards={[
          {
            id: 'foto',
            title: 'Foto',
            content: image ? (
              <img
                src={image}
                alt="Foto elegida"
                draggable={false}
                style={frame}
                onLoad={({ currentTarget: photo }) => setRatio(photo.naturalWidth / photo.naturalHeight)}
              />
            ) : (
              <p className="admin-empty">Elige una foto para empezar.</p>
            ),
          },
          { id: 'sin', title: TITLES.sin, content: panel('sin') },
          { id: 'con', title: TITLES.con, content: panel('con') },
        ]}
      />
    </div>
  )
}
