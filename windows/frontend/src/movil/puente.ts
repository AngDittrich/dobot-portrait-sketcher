/**
 * Lo que la app sabe hacer y una página no: sockets. En Android está en
 * `movil/android/.../RobotPlugin.java`; en la computadora, en `escritorio/enlace.cjs`.
 */
export interface Feedback {
  /** Milisegundos desde que llegó. */
  ageMs: number
  mode: number
  pose: number[]
  angles: number[]
}

export interface Puente {
  open(host: string): Promise<void>
  ask(command: string, move: boolean, timeoutMs: number): Promise<string>
  stop(): Promise<void>
  feedback(): Promise<Feedback | null>
  close(): Promise<void>
}

type Desktop = { call(method: string, options: object): Promise<{ data?: unknown; error?: string }> }
type Native = { nativePromise(plugin: string, method: string, options: object): Promise<unknown> }

async function call(method: string, options: object = {}): Promise<unknown> {
  const { mg400: desktop, Capacitor: native } = window as unknown as { mg400?: Desktop; Capacitor?: Native }
  if (desktop) {
    const { data, error } = await desktop.call(method, options)
    if (error) throw new Error(error)
    return data
  }
  if (!native) throw new Error('Abre esta pantalla desde la app: el navegador no puede hablar con el robot.')
  return native.nativePromise('Mg400', method, options)
}

export const puente: Puente = {
  open: async (host) => void (await call('open', { host })),
  ask: async (command, move, timeoutMs) =>
    ((await call('ask', { command, move, timeoutMs })) as { reply: string }).reply,
  stop: async () => void (await call('stop')),
  feedback: async () => {
    const data = (await call('feedback')) as Partial<Feedback> | null
    return data?.pose ? (data as Feedback) : null
  },
  close: async () => void (await call('close')),
}
