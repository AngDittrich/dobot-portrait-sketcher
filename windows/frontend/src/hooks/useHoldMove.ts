import { useCallback, useEffect, useRef, useState } from 'react'

/**
 * Mover mientras se mantiene apretado. Pide tramos cortos uno tras otro y deja
 * de pedirlos al soltar: si la página se cierra o se corta la red, el brazo se
 * queda sin órdenes y se para solo. Cada vez que se aprieta lleva su número,
 * para que el robot ignore un tramo que llegue después de soltar.
 */
export function useHoldMove<Axis extends string>(handlers: {
  /** Pide un tramo. Si falla, el gesto termina. */
  step: (axis: Axis, gesture: number) => Promise<void>
  /** Avisa que se soltó y espera a que la punta quede quieta. */
  stop: (gesture: number) => Promise<void>
}) {
  const latest = useRef(handlers)
  useEffect(() => {
    latest.current = handlers
  })
  const [holding, setHolding] = useState(false)
  const active = useRef<number | null>(null)
  const last = useRef(0)
  const stopping = useRef<Promise<void>>(Promise.resolve())

  const release = useCallback(() => {
    const gesture = active.current
    if (gesture === null) return
    active.current = null
    // Sale ya, sin esperar al tramo que va en camino.
    stopping.current = latest.current.stop(gesture).catch(() => undefined)
  }, [])

  const press = useCallback(
    (axis: Axis) => {
      if (active.current !== null) return
      const gesture = Math.max(Date.now(), last.current + 1)
      last.current = gesture
      active.current = gesture
      setHolding(true)
      const before = stopping.current
      void (async () => {
        await before
        try {
          while (active.current === gesture) await latest.current.step(axis, gesture)
        } catch {
          // El aviso ya lo dejó quien pidió el tramo.
          if (active.current === gesture) release()
        }
        await stopping.current
        if (active.current === null) setHolding(false)
      })()
    },
    [release],
  )

  // Soltar fuera de la página no siempre avisa al botón.
  useEffect(() => {
    const onHide = () => {
      if (document.hidden) release()
    }
    window.addEventListener('blur', release)
    window.addEventListener('pointerup', release)
    window.addEventListener('pointercancel', release)
    document.addEventListener('visibilitychange', onHide)
    return () => {
      window.removeEventListener('blur', release)
      window.removeEventListener('pointerup', release)
      window.removeEventListener('pointercancel', release)
      document.removeEventListener('visibilitychange', onHide)
      release()
    }
  }, [release])

  return { holding, press, release }
}
