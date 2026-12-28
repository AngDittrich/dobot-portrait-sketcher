import type { Puente } from './puente'

/**
 * Un MG400 que solo existe en la pantalla, para usar la app sin robot. Contesta
 * lo que contestaría el controlador, así que `robot.ts` no nota la diferencia.
 * No imita cargas, choques ni los límites de cada articulación.
 */

type Pose = [number, number, number, number]

const J4_START = -50
/** mm/s con SpeedFactor y SpeedL en 100. */
const FULL_SPEED = 400
/** A dónde lleva el brazo la mano imaginaria: las esquinas de una hoja A5. */
const HAND: Pose[] = [
  [367.5, 105, -60, J4_START + 15.9],
  [219.5, -105, -60, J4_START - 25.6],
]
/** Lo que tarda el controlador en contestar. */
const REPLY_MS = 40

const degrees = (radians: number) => (radians * 180) / Math.PI
const base = (pose: Pose) => degrees(Math.atan2(pose[1], pose[0]))

export function simulado(): Puente {
  const pose: Pose = [300, 0, 20, J4_START]
  let mode = 4
  let drags = 0
  let factor = 100
  let queue: { to: Pose; speed: number }[] = []
  let last = performance.now()

  /** Avanza la cola por el tiempo que pasó desde la última pregunta. */
  function advance() {
    let left = (performance.now() - last) / 1000
    last = performance.now()
    while (left > 0 && queue.length) {
      const { to, speed } = queue[0]
      const rate = (FULL_SPEED * factor * speed) / 10000
      const far = Math.hypot(to[0] - pose[0], to[1] - pose[1], to[2] - pose[2]) || Math.abs(to[3] - pose[3])
      const part = far > 0 ? Math.min(1, (rate * left) / far) : 1
      pose.forEach((value, i) => (pose[i] = part === 1 ? to[i] : value + (to[i] - value) * part))
      if (part < 1) return
      queue.shift()
      left -= far / rate
    }
  }

  function stopAs(next: number) {
    advance()
    queue = []
    mode = next
  }

  function shown(): number {
    return mode === 5 && queue.length ? 7 : mode
  }

  function angles(): number[] {
    const j1 = base(pose)
    return [j1, 0, 0, pose[3] - j1]
  }

  function run(command: string): [number, string] {
    advance()
    const [, name, args] = /^(\w+)\((.*)\)$/.exec(command) ?? []
    switch (name) {
      case 'RobotMode':
        return [0, String(shown())]
      case 'GetPose':
        return [0, `${pose.join(',')},0,0`]
      case 'GetAngle':
        return [0, `${angles().join(',')},0,0`]
      case 'GetErrorID':
        return [0, '[]']
      case 'SpeedFactor':
        factor = Number(args)
        return [0, '']
      case 'EnableRobot':
        if (mode !== 6) mode = 5
        return [0, '']
      case 'StartDrag':
        if (mode !== 5 || queue.length) return [-1, '']
        mode = 6
        queue.push({ to: HAND[drags++ % HAND.length], speed: 10000 / factor / 2 })
        return [0, '']
      case 'StopDrag':
        if (mode === 6) stopAs(5)
        return [0, '']
      case 'DisableRobot':
        stopAs(4)
        return [0, '']
      case 'ResetRobot':
        queue = []
        return [0, '']
      case 'MovL': {
        if (mode !== 5) return [-1, '']
        const to = args.split(',').slice(0, 4).map(Number) as Pose
        queue.push({ to, speed: Number(/SpeedL=(\d+)/.exec(args)?.[1] ?? 20) })
        return [0, '']
      }
      case 'ClearError':
      case 'Continue':
      case 'User':
      case 'Tool':
        return [0, '']
      default:
        return [-10000, '']
    }
  }

  return {
    open: async () => undefined,
    ask: async (command) => {
      await new Promise((done) => window.setTimeout(done, REPLY_MS))
      const [code, value] = run(command)
      return `${code},{${value}},${command};`
    },
    stop: async () => {
      await new Promise((done) => window.setTimeout(done, REPLY_MS))
      stopAs(9)
    },
    feedback: async () => {
      advance()
      return { ageMs: 0, mode: shown(), pose: [...pose], angles: angles() }
    },
    close: async () => stopAs(4),
  }
}
