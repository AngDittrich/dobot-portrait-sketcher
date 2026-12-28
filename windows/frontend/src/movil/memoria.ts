import type { Saved } from './robot'

const HOST = 'mg400.ip'
const SHEET = 'mg400.hoja'

/** La LAN1 del MG400 siempre es esta. */
export const LAN1 = '192.168.1.6'

export const readHost = () => localStorage.getItem(HOST) ?? LAN1
export const writeHost = (host: string) => localStorage.setItem(HOST, host)

const store = (key: string) => ({
  read(): Saved {
    const empty: Saved = { corners: null, sheet: 'a5', lift_mm: 8 }
    try {
      return { ...empty, ...(JSON.parse(localStorage.getItem(key) ?? '{}') as Partial<Saved>) }
    } catch {
      return empty
    }
  },
  write(next: Saved): void {
    localStorage.setItem(key, JSON.stringify(next))
  },
})

export const hoja = store(SHEET)
/** Aparte, para que una prueba sin robot no pise la calibración real. */
export const hojaSimulada = store(`${SHEET}.simulada`)
