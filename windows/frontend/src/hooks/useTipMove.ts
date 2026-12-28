import { useEffect, useState } from 'react'
import type { TipAxis, TipSize } from '../components/admin/TipPad'
import type { AdminActions } from './useAdminActions'
import { useHoldMove } from './useHoldMove'

/** Porcentaje de velocidad para los pasos por toque. */
const STEP_SPEED = 20

/** Mover la punta por pasos o en Continuo. Lo usan Calibración y el celular. */
export function useTipMove(actions: AdminActions, { ready, busy }: { ready: boolean; busy: boolean }) {
  const [stepping, setStepping] = useState(false)
  const [size, setSize] = useState<TipSize>(1)
  const [holdSpeed, setHoldSpeed] = useState(10)

  async function nudge(axis: TipAxis) {
    if (!ready || busy || stepping || size === 'hold') return
    setStepping(true)
    try {
      await actions.send({ action: 'step', axis, mm: size, speed: STEP_SPEED })
    } catch {
      // El aviso ya lo dejó el hook.
    } finally {
      setStepping(false)
    }
  }

  const { holding, press, release } = useHoldMove<TipAxis>({
    step: (axis, gesture) => actions.send({ action: 'hold', axis, speed: holdSpeed, gesture }),
    stop: actions.holdStop,
  })

  // Si empieza un dibujo con el botón apretado, se suelta.
  useEffect(() => {
    if (busy) release()
  }, [busy, release])

  return { size, setSize, holdSpeed, setHoldSpeed, stepping, holding, nudge, press, release }
}
