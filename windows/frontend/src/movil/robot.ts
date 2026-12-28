import type { AdminCommand, AdminStatus, Corners, SavedCorners, CornerPose, RobotPose, SpotId } from '../lib/api'
import { REACH_MAX, REACH_MIN, clipReach, papers, quadFrom, reachErrors, spot, summary } from './hoja'
import type { Feedback, Puente } from './puente'

/**
 * El MG400 sin PC: arma las órdenes y contesta lo que la pantalla le pide a
 * `/api/admin/*`. Los límites y el modo Continuo son los de
 * `backend/app/robot/client.py`. A diferencia de la PC, mover nunca habilita el
 * brazo ni borra una alarma: eso se pide con su botón.
 */

type Xyz = [number, number, number]

/** Muñeca de toda la hoja, en grados. */
const J4_FIXED = -50
const J4_TOLERANCE = 1
/** Porcentaje global. Con él, SpeedL=100 son 80 mm/s. */
const FACTOR = 20
const FULL_SPEED = 400
const TRAVEL = 100
const STEP_SPEED = 20
const STEP_MAX = 10
const HOLD_STEP_S = 0.15
const HOLD_LEAD_S = 0.15
const HOLD_MAX = 20
/** Bajando va más lento: la punta puede llegar al papel con el botón apretado. */
const HOLD_LOWER_MAX = 5
const STUCK_MS = 2000
const POLL_MS = 15
const FRESH_MS = 100
const QUEUE_FULL = -30000
const QUEUE_RETRIES = 20
const DASHBOARD_MS = 3000
const MOVE_MS = 5000
const STOP_MS = 2500

/** Suelto por el botón del antebrazo o por StartDrag. */
const DRAG = 6

const MODES: Record<number, string> = {
  1: 'Iniciando',
  2: 'Freno puesto',
  3: 'Apagado',
  4: 'Deshabilitado',
  5: 'Habilitado',
  6: 'Suelto, se mueve con la mano',
  7: 'En movimiento',
  8: 'Grabando',
  9: 'Con alarma',
  10: 'En pausa',
  11: 'Chocó con algo',
}
const ALARMS: Record<number, string> = {
  16: 'cinemática inversa: singularidad',
  17: 'cinemática inversa: sin solución',
  18: 'la pose toca el límite de una articulación',
  22: 'cambio de orientación del brazo',
  23: 'un punto del tramo recto queda fuera del área de trabajo',
}
const AXES: Record<string, [number, number]> = {
  'X+': [0, 1],
  'X-': [0, -1],
  'Y+': [1, 1],
  'Y-': [1, -1],
  'Z+': [2, 1],
  'Z-': [2, -1],
}

const sleep = (ms: number) => new Promise<void>((done) => window.setTimeout(done, ms))
const now = () => performance.now()
const wrap = (angle: number) => ((((angle + 180) % 360) + 360) % 360) - 180
const degrees = (radians: number) => (radians * 180) / Math.PI
/** El MG400 marca error si una orden le pide llegar exactamente a 0. */
const nonzero = (value: number) => (Math.abs(value) >= 0.001 ? value : value >= 0 ? 0.001 : -0.001)

function numbers(value: string): number[] {
  return value.split(',').map(Number)
}

class Stopped extends Error {
  constructor() {
    super('el movimiento se detuvo')
  }
}

/** Ajustes que se quedan en este equipo. */
export interface Saved {
  corners: SavedCorners | null
  sheet: string
  lift_mm: number
}

export class Robot {
  private readonly link: Puente
  private readonly store: { read(): Saved; write(next: Saved): void }
  private host = ''
  /** Sube con cada paro o interrupción: lo que empezó antes ya no manda órdenes. */
  private run = 0
  private prepared = false
  private wristAlone = false
  private moving = false
  private target: Xyz | null = null
  private gesture = 0
  private dead = 0
  private cut = 0
  private due = 0
  /** Cuándo cambió de estado por una orden: los paquetes de antes ya no valen. */
  private changed = 0

  constructor(link: Puente, store: { read(): Saved; write(next: Saved): void }) {
    this.link = link
    this.store = store
  }

  async connect(host: string): Promise<void> {
    this.interrupt()
    this.host = host
    await this.link.open(host)
    try {
      await this.dash('RobotMode()')
    } catch (error) {
      await this.link.close()
      throw error
    }
  }

  async disconnect(): Promise<void> {
    this.interrupt()
    await this.link.close()
  }

  /** Deja de mandar órdenes. El brazo termina la que ya tenía. */
  interrupt(): void {
    this.run += 1
    this.dead = this.cut = this.gesture
    this.forget()
  }

  /** Contesta como el servidor. Se conecta con `setTransport`. */
  request = async (path: string, body: unknown): Promise<unknown> => {
    const data = body as Record<string, unknown>
    switch (path) {
      case '/api/admin/status':
        return this.status()
      case '/api/admin/command':
        return this.command(data as unknown as AdminCommand)
      case '/api/admin/pose':
        return this.pose()
      case '/api/admin/calibration':
        return summary(data.corners as Corners, Number(data.margin_mm))
      case '/api/admin/goto':
        return this.goto(data)
      case '/api/admin/area':
        return this.area(data)
      case '/api/admin/settings':
        if (data.corners) quadFrom(data.corners as Corners)
        this.store.write({
          corners: data.corners as SavedCorners | null,
          sheet: String(data.sheet),
          lift_mm: Number(data.lift_mm),
        })
        return data
      default:
        throw new Error('eso se hace desde la PC')
    }
  }

  // ---------- Órdenes sueltas ----------

  private async reply(command: string, move: boolean): Promise<{ code: number; value: string }> {
    let raw: string
    try {
      raw = await this.link.ask(command, move, move ? MOVE_MS : DASHBOARD_MS)
    } catch (error) {
      this.forget()
      throw error
    }
    const code = /^\s*(-?\d+)/.exec(raw)
    if (!code) throw new Error('el robot contestó algo que no se entiende')
    return { code: Number(code[1]), value: /\{(.*?)\}/s.exec(raw)?.[1] ?? '' }
  }

  private async dash(command: string): Promise<string> {
    const { code, value } = await this.reply(command, false)
    if (/^(Enable|Disable|Reset|StartDrag|StopDrag|ClearError)/.test(command)) this.changed = now()
    if (code !== 0) throw new Error(`el robot rechazó ${command} (${code})`)
    return value
  }

  private async move(run: number, command: string): Promise<void> {
    for (let attempt = 1; ; attempt++) {
      if (run !== this.run) throw new Stopped()
      const { code } = await this.reply(command, true)
      if (code === 0) return
      if (code !== QUEUE_FULL || attempt >= QUEUE_RETRIES) {
        this.forget()
        throw new Error((await this.alarms()) || `el robot rechazó el movimiento (${code})`)
      }
      await sleep(Math.min(50 * attempt, 1000))
    }
  }

  private async alarms(): Promise<string> {
    try {
      const codes = ((await this.dash('GetErrorID()')).match(/-?\d+/g) ?? []).map(Number).filter(Boolean)
      return [...new Set(codes)].map((code) => ALARMS[code] ?? `alarma ${code}`).join('; ')
    } catch {
      return ''
    }
  }

  /** Lo que se sabía del brazo ya no vale: antes de mover se vuelve a preguntar. */
  private forget(): void {
    this.prepared = false
    this.target = null
  }

  private async fresh(limit: number): Promise<Feedback | null> {
    const data = await this.link.feedback()
    return data && data.ageMs <= limit && now() - data.ageMs > this.changed ? data : null
  }

  private async readPose(): Promise<number[]> {
    const pose = numbers(await this.dash('GetPose()')).slice(0, 4)
    // Un GetPose de ceros, mandado como destino, cierra el controlador.
    if (pose.length < 4 || pose.some((v) => !Number.isFinite(v)) || Math.hypot(pose[0], pose[1]) < 50) {
      throw new Error('no se pudo leer la posición de la punta')
    }
    return pose
  }

  private async readAngles(): Promise<number[]> {
    const angles = numbers(await this.dash('GetAngle()')).slice(0, 4)
    if (angles.length < 4 || angles.some((v) => !Number.isFinite(v))) throw new Error('no se pudieron leer los ángulos')
    return angles
  }

  // ---------- Antes de mover ----------

  private async ready(run: number): Promise<void> {
    const mode = (await this.fresh(FRESH_MS))?.mode ?? Number(await this.dash('RobotMode()'))
    if (mode === DRAG) throw new Error('El brazo está suelto. Aprieta su botón para fijarlo.')
    if (mode !== 5 && mode !== 7) {
      this.forget()
      throw new Error(`${MODES[mode] ?? 'El robot no está listo'}. Toca Habilitar para mover el brazo.`)
    }
    if (this.prepared) return
    this.target = null
    await this.dash('User(0)')
    await this.dash('Tool(0)')
    await this.dash('Continue()')
    await this.dash(`SpeedFactor(${FACTOR})`)
    await this.measureWrist()
    if (run !== this.run) throw new Stopped()
    this.prepared = true
  }

  /** ¿R = J1 + J4, lo normal en el MG400, o R = J4? */
  private async measureWrist(): Promise<void> {
    const angles = await this.readAngles()
    const pose = await this.readPose()
    if (Math.abs(angles[0]) < 2) return
    if (Math.abs(wrap(pose[3] - angles[0] - angles[3])) <= 1) this.wristAlone = false
    else if (Math.abs(wrap(pose[3] - angles[3])) <= 1) this.wristAlone = true
  }

  private r(x: number, y: number): number {
    return nonzero((this.wristAlone ? 0 : degrees(Math.atan2(y, x))) + J4_FIXED)
  }

  private movl([x, y, z]: Xyz, speed: number, blend = 1): string {
    const place = [x, y, z].map((value) => nonzero(value).toFixed(3)).join(',')
    return `MovL(${place},${this.r(x, y).toFixed(3)},SpeedL=${speed},AccL=100,CP=${blend})`
  }

  /** Lo que le falta a la punta. El giro cuenta como mm. */
  private async gap(target: Xyz): Promise<number> {
    const pose = (await this.fresh(FRESH_MS))?.pose ?? (await this.readPose())
    const far = Math.hypot(pose[0] - target[0], pose[1] - target[1], pose[2] - target[2])
    return Math.max(far, Math.abs(wrap(pose[3] - this.r(target[0], target[1]))))
  }

  /** De dónde sale el siguiente paso: del último destino si ahí sigue, para no acumular error. */
  private async rest(): Promise<Xyz> {
    const pose = await this.readPose()
    const last = this.target
    if (last && Math.hypot(pose[0] - last[0], pose[1] - last[1], pose[2] - last[2]) <= 0.3) return last
    return [pose[0], pose[1], pose[2]]
  }

  private async arrive(run: number, target: Xyz): Promise<void> {
    let closest = Infinity
    let since = now()
    while (true) {
      if (run !== this.run) throw new Stopped()
      const gap = await this.gap(target)
      if (gap <= 0.05) return
      if (gap < closest - 0.02) {
        closest = gap
        since = now()
      }
      const still = now() - since
      if (still > 300 && gap <= 0.3) return
      if (still > STUCK_MS) await this.stuck()
      await sleep(POLL_MS)
    }
  }

  private async stuck(): Promise<never> {
    this.forget()
    const alarm = await this.alarms()
    throw new Error(alarm || 'el brazo dejó de avanzar: puede ser un límite o una alarma')
  }

  private async travel(run: number, target: Xyz, speed: number): Promise<void> {
    await this.move(run, this.movl(target, speed))
    this.target = target
    await this.arrive(run, target)
  }

  /** Un movimiento a la vez. */
  private async alone<T>(work: (run: number) => Promise<T>): Promise<T> {
    if (this.moving) throw new Error('el brazo todavía se está moviendo')
    this.moving = true
    const run = this.run
    try {
      await this.ready(run)
      return await work(run)
    } finally {
      this.moving = false
    }
  }

  // ---------- Pasos y Continuo ----------

  private step(axis: string, mm: number): Promise<void> {
    const [index, sign] = AXES[axis] ?? []
    if (index === undefined || !(mm > 0 && mm <= STEP_MAX)) throw new Error('paso mal pedido')
    return this.alone(async (run) => {
      const base = await this.rest()
      const target: Xyz = [...base]
      target[index] += sign * mm
      if (index < 2) {
        const inside = clipReach(base[0], base[1], target[0], target[1])
        if (!inside) throw new Error('hasta ahí llega el brazo')
        target[0] = inside[0]
        target[1] = inside[1]
      }
      await this.travel(run, target, STEP_SPEED)
    })
  }

  /**
   * Un tramo corto del modo Continuo. No sale hasta que la punta casi alcanza
   * al anterior: al soltar, o si se corta la red, solo queda ese recorrido.
   */
  private async hold(axis: string, speed: number, gesture: number): Promise<void> {
    const [index, sign] = AXES[axis] ?? []
    if (index === undefined) throw new Error('movimiento continuo mal pedido')
    if (gesture && gesture === this.cut) throw new Stopped()
    if (gesture === this.dead) return
    const rate = Math.min(axis === 'Z-' ? HOLD_LOWER_MAX : HOLD_MAX, Math.max(1, speed || 10))
    const run = this.run
    if (gesture !== this.gesture) {
      if (this.moving) throw new Error('el brazo todavía se está moviendo')
      this.gesture = gesture
      await this.ready(run)
      this.target = await this.rest()
      this.due = 0
    } else {
      let closest = Infinity
      let since = now()
      while (gesture !== this.dead) {
        if (!this.target) throw new Stopped()
        const gap = await this.gap(this.target)
        if (gap < closest - 0.05) {
          closest = gap
          since = now()
        }
        if (gap <= rate * HOLD_LEAD_S && now() >= this.due) break
        if (now() - since > STUCK_MS) await this.stuck()
        await sleep(POLL_MS)
      }
    }
    const base = this.target
    if (gesture === this.dead || !base) return
    const size = rate * HOLD_STEP_S
    const target: Xyz = [...base]
    target[index] += sign * size
    if (index < 2) {
      const inside = clipReach(base[0], base[1], target[0], target[1])
      if (!inside) return sleep(100)
      target[0] = inside[0]
      target[1] = inside[1]
    }
    // Un poco más rápido que lo pedido: el ritmo lo pone la espera.
    const percent = Math.ceil(((rate * 1.25) / ((FULL_SPEED * FACTOR) / 100)) * 100)
    this.target = target
    this.due = Math.max(this.due, now()) + (size / rate) * 1000
    await this.move(run, this.movl(target, percent, 100))
  }

  private async holdStop(gesture: number): Promise<void> {
    this.dead = gesture
    if (this.gesture !== gesture) return
    const limit = now() + 1500
    while (this.target && now() < limit && (await this.gap(this.target)) >= 0.05) await sleep(30)
  }

  // ---------- La hoja ----------

  /** Devuelve la muñeca a su ángulo antes de viajar, subiendo la pluma. */
  private async fixWrist(run: number, height: number): Promise<void> {
    const off = async (angles: number[]) => Math.abs(wrap(angles[3] - J4_FIXED)) > J4_TOLERANCE
    let angles = await this.readAngles()
    if (!(await off(angles))) return
    const pose = await this.readPose()
    await this.travel(run, [pose[0], pose[1], Math.max(pose[2], height)], TRAVEL)
    angles = await this.readAngles()
    if (await off(angles)) throw new Error('la muñeca no quedó en su ángulo: revisa que nada la detenga')
  }

  /** Sube derecho hasta `height` si la punta está más abajo. */
  private async raise(run: number, height: number): Promise<void> {
    await this.fixWrist(run, height)
    const [x, y, z] = await this.readPose()
    if (z < height - 0.5) await this.travel(run, [x, y, height], TRAVEL)
  }

  private async goto(data: Record<string, unknown>): Promise<CornerPose> {
    const lift = Math.max(0, Number(data.lift_mm) || 0)
    let point: CornerPose
    if (data.point) {
      point = data.point as CornerPose
    } else {
      const quad = quadFrom(data.corners as Corners)
      const [problem] = reachErrors(quad)
      if (problem) throw new Error(problem)
      point = spot(quad, data.corner as SpotId)
    }
    const { x, y, z } = point
    const radius = Math.hypot(x, y)
    if (!Number.isFinite(z) || !(radius >= REACH_MIN && radius <= REACH_MAX)) {
      throw new Error('ese punto queda fuera del alcance del brazo')
    }
    await this.alone(async (run) => {
      await this.raise(run, z + lift)
      await this.travel(run, [x, y, z + lift], TRAVEL)
      if (lift > 0) await this.travel(run, [x, y, z], TRAVEL)
    })
    return point
  }

  private async area(data: Record<string, unknown>): Promise<{ width_mm: number; height_mm: number; label: string }> {
    const lift = Number(data.lift_mm)
    // Se recorre con la pluma arriba o no se recorre.
    if (!(lift >= 2)) throw new Error('la pluma tiene que subir al menos 2 mm')
    const quad = quadFrom(data.corners as Corners)
    const [problem] = reachErrors(quad)
    if (problem) throw new Error(problem)
    await this.alone(async (run) => {
      const route = (['center', 'tl', 'tr', 'br', 'bl', 'tl'] as const).map((id) => spot(quad, id))
      await this.raise(run, Math.max(...route.map(({ z }) => z)) + lift)
      for (const { x, y, z } of route) await this.travel(run, [x, y, z + lift], TRAVEL)
    })
    return { width_mm: quad.width, height_mm: quad.height, label: quad.label }
  }

  private async pose(): Promise<RobotPose> {
    if (this.moving) throw new Error('el brazo todavía se está moviendo')
    await this.dash('User(0)')
    await this.dash('Tool(0)')
    const [x, y, z, r] = await this.readPose()
    const angles = await this.readAngles()
    return { x, y, z, r, j4: angles[3] }
  }

  // ---------- Energía y paro ----------

  private async stop(): Promise<void> {
    this.interrupt()
    const late = sleep(STOP_MS).then(() => {
      throw new Error('el robot no confirmó el PARO')
    })
    try {
      await Promise.race([this.link.stop(), late])
    } finally {
      this.changed = now()
    }
  }

  private async command(body: AdminCommand): Promise<{ command: string; code: number; value: string }> {
    switch (body.action) {
      case 'estop':
        await this.stop()
        break
      case 'hold':
        await this.hold(body.axis ?? '', Number(body.speed), body.gesture ?? 0)
        break
      case 'holdstop':
        await this.holdStop(body.gesture ?? 0)
        break
      case 'step':
        await this.step(body.axis ?? '', Number(body.mm))
        break
      case 'enable': {
        this.interrupt()
        const run = this.run
        for (const order of ['ClearError()', 'EnableRobot()', 'Continue()']) {
          // Si se aprieta PARO a medio camino, no se vuelve a habilitar.
          if (run !== this.run) throw new Stopped()
          await this.dash(order)
        }
        break
      }
      case 'drag':
        // Suelta los motores, como el botón del antebrazo. Solo con el brazo quieto.
        if (body.on) {
          await this.alone(async (run) => {
            if (Number(await this.dash('RobotMode()')) !== 5) throw new Error('el brazo todavía se está moviendo')
            // Si se aprieta PARO a medio camino, ya no se suelta.
            if (run !== this.run) throw new Stopped()
            await this.dash('StartDrag()')
          })
        } else {
          await this.dash('StopDrag()')
        }
        this.forget()
        break
      case 'disable':
        this.interrupt()
        await this.dash('DisableRobot()')
        break
      case 'reset':
        this.interrupt()
        await this.dash('ResetRobot()')
        // Tras el reinicio, el puerto de movimiento viejo ya no sirve.
        await this.link.open(this.host)
        break
      default:
        throw new Error('eso se hace desde la PC')
    }
    return { command: body.action, code: 0, value: '' }
  }

  private async status(): Promise<AdminStatus> {
    let data = await this.fresh(1000)
    if (!data) {
      const mode = Number(await this.dash('RobotMode()'))
      data = { ageMs: 0, mode, pose: await this.readPose(), angles: await this.readAngles() }
    }
    if (data.mode !== 5 && data.mode !== 7) this.forget()
    const alarm = data.mode === 9 || data.mode === 11 ? (await this.alarms()) || MODES[data.mode] : ''
    const saved = this.store.read()
    let calibration = null
    try {
      if (saved.corners) calibration = summary(saved.corners, 8)
    } catch {
      // Una calibración guardada que ya no vale se vuelve a tomar.
    }
    return {
      backend: 'mg400',
      busy: false,
      connected: true,
      mode: data.mode,
      mode_label: MODES[data.mode] ?? 'Estado desconocido',
      pose: data.pose,
      angles: data.angles,
      alarm_text: alarm,
      frame: { backend: 'mg400', host: this.host, ...saved },
      calibration,
      sheets: papers,
      stack: null,
    }
  }
}
