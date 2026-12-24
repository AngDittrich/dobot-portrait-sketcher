import { useRef, useState } from 'react'
import type { CSSProperties, PointerEvent, ReactNode } from 'react'
import '../styles/swipe.css'

/** Menos de esto es un clic con pulso, no un deslizamiento. */
const SLOP_PX = 8

export interface SwipeCard {
  id: string
  title: string
  content: ReactNode
}

/**
 * Tarjetas que se pasan deslizando con el dedo o el mouse, con los títulos o
 * con las flechas. `--swipe-card` (CSS) es el ancho de cada una: lo que sobra
 * deja asomar a las vecinas.
 */
export function SwipeCards({
  cards,
  index,
  onChange,
}: {
  cards: SwipeCard[]
  index: number
  onChange: (index: number) => void
}) {
  const start = useRef<{ x: number; id: number } | null>(null)
  const swiped = useRef(false)
  const [drag, setDrag] = useState<number | null>(null)

  const go = (next: number) => onChange(Math.min(cards.length - 1, Math.max(0, next)))

  function down(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return
    start.current = { x: event.clientX, id: event.pointerId }
    swiped.current = false
  }

  function move(event: PointerEvent<HTMLDivElement>) {
    if (start.current?.id !== event.pointerId) return
    const distance = event.clientX - start.current.x
    if (drag === null) {
      if (Math.abs(distance) < SLOP_PX) return
      swiped.current = true
      event.currentTarget.setPointerCapture(event.pointerId)
    }
    // En las puntas ofrece resistencia: no hay otra tarjeta de ese lado.
    const edge = (index === 0 && distance > 0) || (index === cards.length - 1 && distance < 0)
    setDrag(edge ? distance / 4 : distance)
  }

  function end(event: PointerEvent<HTMLDivElement>) {
    if (start.current?.id !== event.pointerId) return
    start.current = null
    if (drag === null) return
    setDrag(null)
    const enough = event.currentTarget.clientWidth * 0.12
    if (event.type === 'pointerup' && Math.abs(drag) > enough) go(index + (drag < 0 ? 1 : -1))
  }

  return (
    <div
      className="swipe"
      onKeyDown={(event) => {
        if (event.key === 'ArrowRight') go(index + 1)
        if (event.key === 'ArrowLeft') go(index - 1)
      }}
    >
      <div className="swipe-tabs">
        {cards.map((card, position) => (
          <button
            key={card.id}
            type="button"
            className="swipe-tab"
            aria-pressed={position === index}
            onClick={() => go(position)}
          >
            {card.title}
          </button>
        ))}
      </div>
      <div
        className="swipe-view"
        onPointerDown={down}
        onPointerMove={move}
        onPointerUp={end}
        onPointerCancel={end}
        onClickCapture={(event) => {
          // Soltar el dedo encima de un botón no debe presionarlo.
          if (!swiped.current) return
          swiped.current = false
          event.preventDefault()
          event.stopPropagation()
        }}
      >
        <div
          className={`swipe-track${drag === null ? '' : ' is-dragging'}`}
          style={{ '--swipe-index': index, '--swipe-drag': `${drag ?? 0}px` } as CSSProperties}
        >
          {cards.map((card, position) => (
            <div
              key={card.id}
              className={`swipe-slide${position === index ? ' is-active' : ''}`}
              onClick={position === index ? undefined : () => go(position)}
            >
              <section className="swipe-body" aria-label={card.title} inert={position !== index}>
                {card.content}
              </section>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
