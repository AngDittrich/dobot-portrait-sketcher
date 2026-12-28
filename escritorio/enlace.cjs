/**
 * Los tres puertos del MG400: 29999 (estado), 30003 (movimiento) y 30004 (pose
 * cada 8 ms). Hace lo mismo que `RobotLink.java` de la app de Android: solo
 * lleva texto. Qué se manda y con qué límites lo decide `src/movil/robot.ts`.
 */
const net = require('node:net')

const DASHBOARD = 29999
const MOVE = 30003
const FEEDBACK = 30004
const PACKET = 1440
const CONNECT_MS = 3000
// Tras los primeros bytes, silencio que da por terminada una respuesta sin `;`.
const SILENCE_MS = 120
const STOP_MS = 1000
const STOP = 'EmergencyStop'

function connect(host, port) {
  return new Promise((resolve, reject) => {
    const socket = net.connect({ host, port, noDelay: true })
    const fail = () => {
      socket.destroy()
      reject(new Error(`el robot no contesta en ${host}`))
    }
    const timer = setTimeout(fail, CONNECT_MS)
    socket.once('error', fail)
    socket.once('connect', () => {
      clearTimeout(timer)
      socket.off('error', fail)
      // El cierre lo cuenta `close`; sin esto, un error tumbaría el programa.
      socket.on('error', () => undefined)
      resolve(socket)
    })
  })
}

/** Un puerto de texto: una orden a la vez, cada una con su respuesta. */
class Channel {
  constructor(host, port, onStopReply) {
    this.host = host
    this.port = port
    this.onStopReply = onStopReply
    this.socket = null
    this.text = ''
    this.waiting = null
    this.turn = Promise.resolve()
    this.closed = false
  }

  /** Manda una orden y espera su respuesta. Nunca la repite: podría mover dos veces. */
  ask(command, timeoutMs) {
    const answer = this.turn.then(() => this.exchange(command, timeoutMs))
    this.turn = answer.catch(() => undefined)
    return answer
  }

  async open() {
    if (this.socket) return
    const socket = await connect(this.host, this.port)
    if (this.closed) {
      socket.destroy()
      throw new Error('sin conexión con el robot')
    }
    this.text = ''
    this.socket = socket
    socket.on('data', (data) => this.receive(data.toString('utf8')))
    // El controlador cierra los sockets sin uso: el siguiente abre otro.
    socket.on('end', () => socket.destroy())
    socket.on('close', () => {
      if (this.socket !== socket) return
      this.socket = null
      this.waiting?.fail(new Error('el robot cerró la conexión'))
    })
  }

  async exchange(command, timeoutMs) {
    if (this.closed) throw new Error('sin conexión con el robot')
    await this.open()
    this.text = ''
    return new Promise((resolve, reject) => {
      const finish = (result, value) => {
        clearTimeout(limit)
        clearTimeout(this.silence)
        this.waiting = null
        result(value)
      }
      const limit = setTimeout(() => {
        this.drop()
        finish(reject, new Error('el robot no responde'))
      }, timeoutMs)
      this.waiting = {
        done: (reply) => finish(resolve, reply),
        fail: (error) => finish(reject, error),
      }
      this.socket.write(`${command}\n`)
    })
  }

  receive(data) {
    this.text += data
    let end
    while ((end = this.text.indexOf(';')) >= 0) {
      const reply = this.text.slice(0, end + 1).trim()
      this.text = this.text.slice(end + 1)
      // La del paro puede venir pegada a la que se espera.
      if (reply.includes(STOP)) this.onStopReply()
      else this.waiting?.done(reply)
    }
    clearTimeout(this.silence)
    if (!this.text.trim()) return
    this.silence = setTimeout(() => {
      const reply = this.text.trim()
      this.text = ''
      if (reply.includes(STOP)) this.onStopReply()
      else this.waiting?.done(reply)
    }, SILENCE_MS)
  }

  /**
   * Abandona una conexión rota. Sin esto, el sistema seguiría reintentando la
   * orden pendiente y el brazo podría moverse al volver la red.
   */
  drop() {
    const socket = this.socket
    this.socket = null
    socket?.resetAndDestroy()
  }

  close() {
    this.closed = true
    const socket = this.socket
    this.socket = null
    this.waiting?.fail(new Error('sin conexión con el robot'))
    socket?.end()
    socket?.destroySoon()
  }
}

class Enlace {
  constructor(host) {
    this.host = host
    this.stops = new Set()
    const stopped = () => {
      for (const resolve of this.stops) resolve(true)
      this.stops.clear()
    }
    this.dashboard = new Channel(host, DASHBOARD, stopped)
    // El 30003 se abre con el primer movimiento: mudo, el controlador lo cierra.
    this.move = new Channel(host, MOVE, stopped)
    this.latest = null
    this.closed = false
  }

  async open() {
    await this.dashboard.open()
    this.listen()
  }

  ask(command, move, timeoutMs) {
    return (move ? this.move : this.dashboard).ask(command, timeoutMs)
  }

  /**
   * Paro. Se escribe sin esperar turno, aunque otra orden siga sin respuesta.
   * Si por ahí no contesta, abre otra conexión.
   */
  async stop() {
    const current = this.dashboard.socket
    if (current) {
      const answer = this.stopReply()
      current.write(`${STOP}()\n`)
      if (await answer) return
    }
    const fresh = await connect(this.host, DASHBOARD)
    try {
      const answer = this.stopReply()
      fresh.on('data', (data) => {
        if (data.toString('utf8').includes(STOP)) this.dashboard.onStopReply()
      })
      fresh.write(`${STOP}()\n`)
      if (!(await answer)) throw new Error('el robot no confirmó el PARO')
    } finally {
      fresh.destroySoon()
    }
  }

  stopReply() {
    return new Promise((resolve) => {
      this.stops.add(resolve)
      setTimeout(() => {
        this.stops.delete(resolve)
        resolve(false)
      }, STOP_MS)
    })
  }

  feedback() {
    if (!this.latest) return null
    const { at, ...rest } = this.latest
    return { ...rest, ageMs: performance.now() - at }
  }

  async listen() {
    if (this.closed) return
    try {
      const socket = await connect(this.host, FEEDBACK)
      if (this.closed) return socket.destroy()
      this.listening = socket
      let rest = Buffer.alloc(0)
      socket.setTimeout(3000, () => socket.destroy())
      socket.on('data', (data) => {
        rest = Buffer.concat([rest, data])
        while (rest.length >= PACKET) {
          // Llegó corrido: se vuelve a conectar para sincronizar.
          if (rest.readInt16LE(0) !== PACKET) return socket.destroy()
          this.latest = parse(rest)
          rest = rest.subarray(PACKET)
        }
      })
      socket.on('end', () => socket.destroy())
      await new Promise((resolve) => socket.once('close', resolve))
    } catch {
      // Sin este puerto la pose se pregunta por el 29999.
    }
    if (!this.closed) this.retry = setTimeout(() => this.listen(), 2000)
  }

  close() {
    this.closed = true
    clearTimeout(this.retry)
    this.listening?.destroy()
    this.dashboard.close()
    this.move.close()
  }
}

function parse(packet) {
  const four = (at) => [0, 1, 2, 3].map((i) => packet.readDoubleLE(at + 8 * i))
  const [x, y, z] = four(624)
  return {
    at: performance.now(),
    mode: Number(packet.readBigInt64LE(24)),
    angles: four(432),
    pose: [x, y, z, packet.readDoubleLE(624 + 40)],
  }
}

module.exports = { Enlace }
