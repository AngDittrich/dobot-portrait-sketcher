import { useRef, useState } from 'react'
import type { CSSProperties, KeyboardEvent, PointerEvent } from 'react'
import { ChevronsLeftRight } from 'lucide-react'
import type { SketchPicture } from '../lib/api'
import '../styles/compare.css'

/** Cuánto mueve la línea cada flecha del teclado, en %. */
const KEY_STEP = 5

/**
 * Dónde va el "antes" dentro del cuadro del "después", en %. Se encima por los
 * ojos y la boca para que al pasar la línea sea la misma cara. Si en alguno no
 * se reconoció la cara, se centra completo.
 */
function placeBefore(before: SketchPicture, after: SketchPicture) {
  let scale = Math.min(after.width / before.width, after.captionTop / before.captionTop)
  let left = (after.width - before.width * scale) / 2
  let top = 0
  if (before.anchor && after.anchor) {
    const [beforeX, beforeY, beforeSize] = before.anchor
    const [afterX, afterY, afterSize] = after.anchor
    scale = afterSize / beforeSize
    left = afterX - beforeX * scale
    top = afterY - beforeY * scale
  }
  return {
    width: `${((before.width * scale) / after.width) * 100}%`,
    left: `${(left / after.width) * 100}%`,
    top: `${(top / after.captionTop) * 100}%`,
    // El rótulo es el mismo en los dos: se enseña solo el del "después".
    clipPath: `inset(0 0 ${(1 - before.captionTop / before.height) * 100}% 0)`,
  }
}

/** Un solo cuadro con una línea vertical: a la izquierda sin IA, a la derecha con IA. */
export function CompareSlider({ before, after }: { before: SketchPicture; after: SketchPicture }) {
  const frame = useRef<HTMLDivElement | null>(null)
  const [split, setSplit] = useState(50)

  function follow(event: PointerEvent<HTMLDivElement>) {
    const box = frame.current?.getBoundingClientRect()
    if (!box) return
    setSplit(Math.min(100, Math.max(0, ((event.clientX - box.left) / box.width) * 100)))
  }

  function onKeyDown(event: KeyboardEvent) {
    const next = {
      ArrowLeft: split - KEY_STEP,
      ArrowRight: split + KEY_STEP,
      Home: 0,
      End: 100,
    }[event.key]
    if (next === undefined) return
    event.preventDefault()
    setSplit(Math.min(100, Math.max(0, next)))
  }

  return (
    <div
      className="compare"
      style={{ '--compare-ratio': after.width / after.height, '--compare-split': `${split}%` } as CSSProperties}
    >
      <div className="compare-titles" aria-hidden="true">
        <span>Antes, sin IA</span>
        <span>Después, con IA</span>
      </div>
      <div
        ref={frame}
        className="compare-frame"
        onPointerDown={(event) => {
          if (event.button !== 0) return
          event.currentTarget.setPointerCapture(event.pointerId)
          follow(event)
        }}
        onPointerMove={(event) => {
          if (event.currentTarget.hasPointerCapture(event.pointerId)) follow(event)
        }}
      >
        <img className="compare-after" src={after.image} alt="Retrato con IA" draggable={false} />
        <div className="compare-before" style={{ height: `${(after.captionTop / after.height) * 100}%` }}>
          <img src={before.image} alt="Retrato sin IA" draggable={false} style={placeBefore(before, after)} />
        </div>
        <div
          className="compare-line"
          role="slider"
          tabIndex={0}
          aria-label="Comparar sin IA y con IA"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(split)}
          onKeyDown={onKeyDown}
        >
          <span className="compare-grip">
            <ChevronsLeftRight size={20} aria-hidden="true" />
          </span>
        </div>
      </div>
    </div>
  )
}
