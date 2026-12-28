/**
 * Cliente del backend Python (FastAPI) que vive en `windows/backend`.
 *
 * En desarrollo el proxy de Vite manda `/api` al backend local, así que
 * basta con dejar `VITE_API_BASE` vacío. Para apuntar a otra máquina
 * (por ejemplo el PC que tiene el robot) se define `VITE_API_BASE=http://IP:8000`.
 */

import { DEFAULT_STYLE } from './drawingStyles'
import type { DrawingStyleId } from './drawingStyles'
import { getAdminToken } from './adminSession'
import { REMOTE } from './remote'

/** Base del backend. Vacío = mismo origen (proxy de Vite en desarrollo). */
export const API_BASE = (import.meta.env.VITE_API_BASE ?? '').trim().replace(/\/$/, '')

export interface SketchResponse {
  /** Identificador del boceto (para mandarlo después al robot). */
  id: string
  /** Vista previa del boceto (data URL PNG). */
  image: string
  /** El mismo dibujo en SVG. */
  svg: string
  /** Trazos en píxeles del recorte. */
  strokes: { points: [number, number][] }[]
  /** Métricas: nº de trazos, longitud en mm, tiempo estimado... */
  stats: Record<string, number | string | boolean> & { ai?: SketchAi }
  /** Centro (x, y) y tamaño de los rasgos en px de la vista previa. `null` si no se reconoció la cara. */
  anchor?: [number, number, number] | null
  /** Altura donde acaba el retrato y empieza el rótulo, en px. */
  caption_top?: number
  /** El otro estilo, de la misma consulta a la IA. Vacío si la IA no entró. */
  others?: Partial<Record<DrawingStyleId, SketchResponse>>
}

/** Vista previa con lo necesario para encimarla con otra de la misma persona. */
export interface SketchPicture {
  image: string
  width: number
  height: number
  anchor: [number, number, number] | null
  captionTop: number
}

export function pictureOf(sketch: SketchResponse): SketchPicture {
  const height = Number(sketch.stats.height)
  return {
    image: sketch.image,
    width: Number(sketch.stats.width),
    height,
    anchor: sketch.anchor ?? null,
    captionTop: sketch.caption_top ?? height,
  }
}

/** Quién puso las líneas. `provider: 'xdog'` es el método sin IA, por gusto o porque la IA falló. */
export interface SketchAi {
  provider: string
  model?: string
  fallback_reason?: string
  /** Carpeta del archivo, si se usó un dibujo guardado en vez de consultar. */
  reused?: string
}

export interface JobResponse {
  job_id: string
  sketch_id: string
  status: string
  est_seconds: number
}

export interface JobStatus {
  job_id: string
  status: 'queued' | 'drawing' | 'done' | 'error'
  progress: number
  eta_seconds: number
  error: string | null
}

/** Quien contesta en lugar del servidor. */
export type Transport = (path: string, body: unknown) => Promise<unknown>

let transport: Transport | null = null

/** La app del celular habla directo con el robot: ahí no hay servidor (`src/movil`). */
export function setTransport(next: Transport): void {
  transport = next
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (transport) {
    return (await transport(path, typeof init?.body === 'string' ? JSON.parse(init.body) : {})) as T
  }
  // Desde otro equipo todo pide el PIN, también cancelar un dibujo.
  const token = REMOTE ? getAdminToken() : null
  const response = await reach(`${API_BASE}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { 'X-Admin-Token': token } : {}),
      ...(init?.headers ?? {}),
    },
  })
  if (!response.ok) {
    const detail = await response.text().catch(() => '')
    const reason = plainDetail(detail)
    // El 401 conserva su prefijo: con él el panel sabe que toca pedir el PIN.
    if (reason && response.status !== 401) throw new Error(reason)
    throw new Error(`Backend ${response.status}${detail ? `: ${detail.slice(0, 200)}` : ''}`)
  }
  return (await response.json()) as T
}

/** Por Wi-Fi una petición puede quedarse colgada: hay que decir que no hay red. */
async function reach(url: string, init: RequestInit): Promise<Response> {
  if (!REMOTE) return fetch(url, init)
  try {
    return await fetch(url, init)
  } catch {
    throw new Error('Sin conexión con la PC. Si el brazo se mueve, usa el paro físico.')
  }
}

/** El motivo que escribe FastAPI en `detail`, sin el JSON alrededor. */
function plainDetail(body: string): string {
  try {
    const { detail } = JSON.parse(body) as { detail?: unknown }
    return typeof detail === 'string' ? detail : ''
  } catch {
    return ''
  }
}

/** Foto (data URL) y rasgos elegidos -> boceto en el servidor.

 * `source: 'ink'` calca lo oscuro, sin modelo. Lleva el rótulo, como un retrato.
 * `style` es el que viene primero; el otro llega en `others` sin otra consulta.
 * `frameRatio` (solo con `ink`) acerca a cabeza y hombros en el marco de la foto.
 * `useAi: false` usa el método sin IA aunque haya clave.
 */
export async function postSketch(
  image: string,
  {
    traits = [],
    style = DEFAULT_STYLE,
    source = 'photo',
    useAi = true,
    reuse = false,
    frameRatio,
  }: {
    traits?: string[]
    style?: DrawingStyleId
    source?: 'photo' | 'ink'
    useAi?: boolean
    /** Si esa foto ya tiene dibujo de la IA guardado, usa ese y no la consulta. */
    reuse?: boolean
    frameRatio?: number
  } = {},
): Promise<SketchResponse> {
  return request<SketchResponse>('/api/sketch', {
    method: 'POST',
    body: JSON.stringify({ image, traits, style, source, reuse, caption: true, frame_ratio: frameRatio && Math.min(3, Math.max(0.3, frameRatio)), params: { use_ai: useAi } }),
  })
}

/** Boceto aprobado -> trabajo de dibujo del robot. */
export async function postJob(sketchId: string): Promise<JobResponse> {
  return request<JobResponse>('/api/jobs', {
    method: 'POST',
    body: JSON.stringify({ sketch_id: sketchId }),
  })
}

/** Corta el dibujo que está en curso. Lo usa la cabina, sin PIN. */
export async function cancelActiveJob(): Promise<{ cancelled: boolean }> {
  return request<{ cancelled: boolean }>('/api/jobs/cancel', { method: 'POST' })
}

/** Progreso del trabajo de dibujo. */
export async function getJob(jobId: string): Promise<JobStatus> {
  return request<JobStatus>(`/api/jobs/${jobId}`)
}

export interface AdminStatus {
  backend: string
  busy: boolean
  connected: boolean
  detail?: string
  mode?: number | null
  mode_label?: string
  pose?: number[]
  angles?: number[]
  alarms?: string
  alarm_text?: string
  frame?: Partial<BoothSettings>
  calibration?: Calibration | null
  sheets?: AdminSheet[]
  /** Hojas que quedan. `null` si no se lleva la cuenta. */
  stack?: PaperStack | null
  stack_error?: string
  /** Por qué el último retrato salió sin IA. Vacío si entró. */
  ai_problem?: string
  /** Ángulo en el que la muñeca se queda siempre (-50). */
  j4_fixed?: number | null
  /** Cómo se calcula R: "j1+j4" (lo normal en el MG400) o "j4". */
  j4_model?: string | null
  /** De dónde sale pose/mode/di/do: "feedback" (puerto 30004, 8 ms) o "sondeo". */
  source?: string
  /** Bits de entradas del controlador (feedback 30004). */
  di_bits?: number | null
  /** Bits de salidas del controlador (feedback 30004): bit i-1 = DOi. */
  do_bits?: number | null
}

export interface PaperStack {
  /** Hojas que había al enseñar las esquinas. */
  taught: number
  left: number
  sheet_mm: number
  /** Cuánto bajó el papel desde entonces. Negativo si hay más hojas. */
  drop_mm: number
  low: boolean
}

export type StackCommand =
  | { action: 'start'; sheets: number; height_mm: number }
  | { action: 'refill'; sheets: number }
  | { action: 'adjust'; delta: number }
  | { action: 'measure' }
  | { action: 'off' }

export interface AdminSheet {
  id: string
  label: string
  short_mm: number
  long_mm: number
  /** Izquierda a derecha, con la hoja horizontal. */
  width_mm: number
  /** De frente al fondo. */
  height_mm: number
  draw_width_mm: number
  draw_height_mm: number
  fits: boolean
  reason: string
}

/** Pose enseñada de una esquina de la hoja, en coordenadas del robot. */
export interface CornerPose {
  x: number
  y: number
  z: number
  r: number
}

/** Las tres esquinas que se enseñan. La cuarta se calcula. */
export type CornerId = 'tl' | 'tr' | 'bl'
export type SpotId = CornerId | 'br' | 'center'
/** Altura medida de la cuarta esquina. Sin ella, sale del plano de las otras. */
export interface FourthHeight {
  br_z?: number
}
export type Corners = Record<CornerId, CornerPose> & FourthHeight & { sheet: string }
/** Lo guardado puede ser de cuando se enseñaban dos esquinas. */
export type SavedCorners = Partial<Corners> & { tl: CornerPose }

export interface RobotPose extends CornerPose {
  j4: number
}

/** Lo que el servidor calcula de unas esquinas: medida, retrato y avisos. */
export interface Calibration {
  width_mm: number
  height_mm: number
  orientation: 'horizontal' | 'vertical'
  angle_deg: number
  /** El ángulo entre las tres tocadas, antes de ponerlas a escuadra. */
  raw_angle_deg: number
  paper: { id: string; label: string; diff_mm: number; matches: boolean } | null
  draw_width_mm: number
  draw_height_mm: number
  /** [x, y, z, r] de las esquinas y el centro. Son las que recorre el brazo. */
  points: Record<SpotId, number[]>
  /** Cuatro esquinas [x, y] de donde cae el retrato. */
  draw_box: number[][]
  /** Grados que la hoja está girada respecto al robot. */
  tilt_deg: number
  errors: string[]
  warnings: string[]
}

export interface AdminCommand {
  action: string
  axis?: string
  mm?: number
  value?: number
  on?: boolean
  index?: number
  /** 0/1 para do/tooldo. */
  status?: number
  /** Peso (0-5 kg) e inercia (0-1) para payload. */
  weight?: number
  inertia?: number
  x?: number
  y?: number
  z?: number
  r?: number
  speed?: number
  /** Palanca derecha del control, de -1 a 1. Gira J4. */
  j4?: number
  /** Una vez que se aprieta un botón en modo Continuo. */
  gesture?: number
}

function adminHeaders(token: string): HeadersInit {
  return { 'X-Admin-Token': token }
}

/** PIN de 4 dígitos → token para el resto del panel. */
export async function unlockAdmin(pin: string): Promise<string> {
  const data = await request<{ token: string }>('/api/admin/unlock', {
    method: 'POST',
    body: JSON.stringify({ pin }),
  })
  return data.token
}

export function adminStatus(token: string): Promise<AdminStatus> {
  return request<AdminStatus>('/api/admin/status', {
    headers: adminHeaders(token),
    signal: REMOTE ? AbortSignal.timeout(4000) : undefined,
  })
}

export interface BoothSettings {
  backend: string
  host: string
  dry_run: boolean
  user: number
  tool: number
  speed_factor: number
  cp_draw: number
  corners: Corners | SavedCorners | null
  lift_mm: number
  margin_mm: number
  sheet: string
  /** Muñeca de toda la hoja. El dibujo y el perímetro la conservan. */
  j4?: number
}

export function saveAdminBooth(token: string, booth: BoothSettings): Promise<BoothSettings> {
  return request<BoothSettings>('/api/admin/settings', {
    method: 'POST',
    headers: adminHeaders(token),
    body: JSON.stringify(booth),
  })
}

/** Registra, recarga o corrige la pila de hojas. */
export function adminStack(token: string, command: StackCommand): Promise<{ stack: PaperStack | null }> {
  return request('/api/admin/stack', {
    method: 'POST',
    headers: adminHeaders(token),
    body: JSON.stringify(command),
  })
}

/** Escribe SYSCOM en el centro de la hoja enseñada. */
export function adminTestDraw(
  token: string,
  body?: { corners?: Corners; lift_mm?: number; margin_mm?: number; speed_factor?: number; cp_draw?: number },
): Promise<{ job_id: string; text: string }> {
  return request('/api/admin/test-draw', {
    method: 'POST',
    headers: adminHeaders(token),
    body: JSON.stringify(body ?? {}),
  })
}

/** Recorre el borde de la hoja con el lápiz arriba. Sin cuerpo, el de las esquinas guardadas. */
export function adminArea(
  token: string,
  body?: { corners?: Corners; lift_mm?: number },
): Promise<{ width_mm: number; height_mm: number; label: string }> {
  return request('/api/admin/area', {
    method: 'POST',
    headers: adminHeaders(token),
    body: JSON.stringify(body ?? {}),
  })
}

/** Medida y avisos de unas esquinas todavía sin guardar. */
export function adminCalibration(
  token: string,
  corners: Corners,
  marginMm: number,
): Promise<Calibration> {
  return request<Calibration>('/api/admin/calibration', {
    method: 'POST',
    headers: adminHeaders(token),
    body: JSON.stringify({ corners, margin_mm: marginMm }),
  })
}

/**
 * Lleva el brazo con el lápiz arriba a una esquina o al centro de la hoja
 * (`corners` completas) o a una esquina suelta (`point`) antes de tener las tres.
 */
export function adminGoto(
  token: string,
  target: { corner: SpotId; corners: Corners } | { point: CornerPose },
  liftMm: number,
): Promise<{ x: number; y: number; z: number; r: number }> {
  return request('/api/admin/goto', {
    method: 'POST',
    headers: adminHeaders(token),
    body: JSON.stringify({ ...target, lift_mm: liftMm }),
  })
}

/** Pose actual, ya en el usuario y la herramienta de la cabina. */
export function adminPose(token: string): Promise<RobotPose> {
  return request<RobotPose>('/api/admin/pose', {
    method: 'POST',
    headers: adminHeaders(token),
  })
}

export function adminCommand(
  token: string,
  command: AdminCommand,
): Promise<{ command: string; code: number; value: string }> {
  return request('/api/admin/command', {
    method: 'POST',
    headers: adminHeaders(token),
    body: JSON.stringify(command),
    signal: REMOTE && command.action === 'estop' ? AbortSignal.timeout(3000) : undefined,
  })
}

export interface AdminActivityJob {
  job_id: string
  sketch_id: string
  status: 'queued' | 'drawing' | 'done' | 'error'
  progress: number
  error: string | null
  /** Segundos Unix; `finished_at` es null mientras sigue dibujando. */
  created_at: number
  finished_at: number | null
}

export interface AdminActivity {
  jobs: AdminActivityJob[]
  totals: { done: number; error: number }
  provider: {
    configured: string
    model: string
    fallback_model: string
    available: Record<string, boolean>
  }
}

export interface AdminServer {
  base_url: string
  device_id: string
  enrolled: boolean
}

export function adminServer(token: string): Promise<AdminServer> {
  return request<AdminServer>('/api/admin/server', { headers: adminHeaders(token) })
}

export function saveAdminServerUrl(token: string, baseUrl: string): Promise<AdminServer> {
  return request<AdminServer>('/api/admin/server', {
    method: 'POST',
    headers: adminHeaders(token),
    body: JSON.stringify({ base_url: baseUrl }),
  })
}

export function enrollAdminServer(token: string, password: string): Promise<AdminServer> {
  return request<AdminServer>('/api/admin/server/enroll', {
    method: 'POST',
    headers: adminHeaders(token),
    body: JSON.stringify({ password }),
  })
}

/** Dibujos recientes, contadores y proveedor de IA (sección Actividad). */
export function adminActivity(token: string): Promise<AdminActivity> {
  return request<AdminActivity>('/api/admin/activity', { headers: adminHeaders(token) })
}

/** Borra los dibujos ya cerrados de la bitácora. El que está en curso se queda. */
export function adminClearJobs(token: string): Promise<{ removed: number }> {
  return request<{ removed: number }>('/api/admin/jobs', {
    method: 'DELETE',
    headers: adminHeaders(token),
  })
}

/** Las `<img>` no mandan headers: el token viaja en la query para la miniatura. */
export function adminSketchPreviewUrl(sketchId: string, token: string): string {
  return `${API_BASE}/api/admin/sketches/${encodeURIComponent(sketchId)}/preview?token=${encodeURIComponent(token)}`
}

export interface ArchiveStep {
  file: string
  title: string
  note: string
}

export interface ArchiveVisit {
  id: string
  folder: string
  created_at: number
  model: string | null
  ai_seconds: number | null
  strokes_before: number | null
  strokes_after: number | null
  estimated_seconds: number | null
  steps: ArchiveStep[]
}

/** Visitas guardadas en disco, para la sección Depuración. */
export function adminArchive(token: string): Promise<{ visits: ArchiveVisit[] }> {
  return request<{ visits: ArchiveVisit[] }>('/api/admin/archive', { headers: adminHeaders(token) })
}

/** Un dibujo de la IA que se puede repetir sin volver a consultarla. */
export interface SavedDrawing {
  folder: string
  file: string
  created_at: number
}

export function adminDrawings(token: string): Promise<{ drawings: SavedDrawing[] }> {
  return request<{ drawings: SavedDrawing[] }>('/api/admin/drawings', { headers: adminHeaders(token) })
}

export function adminSavedSketch(token: string, folder: string): Promise<SketchResponse> {
  return request<SketchResponse>(`/api/admin/archive/${encodeURIComponent(folder)}/sketch`, {
    method: 'POST',
    headers: adminHeaders(token),
  })
}

/** Una etapa del boceto. El `<img>` no puede mandar el header del PIN. */
export function adminArchiveImageUrl(folder: string, file: string, token: string): string {
  return `${API_BASE}/api/admin/archive/${encodeURIComponent(folder)}/${encodeURIComponent(file)}?token=${encodeURIComponent(token)}`
}
