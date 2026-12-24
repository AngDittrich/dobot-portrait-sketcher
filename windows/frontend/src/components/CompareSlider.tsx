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

/**
 * Lado de IA cuando falló: la misma hoja con su rótulo y un robotito con
 * ojos de X en un triángulo. Sin texto a propósito: lo entiende quien opera, no el visitante.
 */
function FailedSheet({ before }: { before: SketchPicture }) {
  return (
    <>
      <img
        className="compare-after"
        src={before.image}
        alt=""
        draggable={false}
        style={{ clipPath: `inset(${(before.captionTop / before.height) * 100}% 0 0 0)` }}
      />
      <div className="compare-failed" style={{ height: `${(before.captionTop / before.height) * 100}%` }}>
        <svg viewBox="0 0 400 360" fill="none" stroke="currentColor" strokeWidth="7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M177 25a27 27 0 0 1 46 0L386 311a27 27 0 0 1-23 40H37a27 27 0 0 1-23-40Z" />
          {/* Antenas y orejas */}
          <circle cx="152" cy="157" r="11" />
          <circle cx="248" cy="157" r="11" />
          <path d="M147 167q-2 14 8 25M253 167q2 14-8 25" />
          <path d="M119 222c-9-18 4-35 26-31M281 222c9-18-4-35-26-31" />
          {/* Cabeza y pantalla */}
          <path d="M200 184c56 0 88 27 88 71 0 43-32 70-88 70s-88-27-88-70c0-44 32-71 88-71Z" />
          <path d="M172 211q28-2 56 0c26 1 42 17 42 42s-16 41-42 43q-28 2-56 0c-26-2-42-18-42-43s16-41 42-42Z" />
          {/* Ojos de X y boca triste */}
          <path d="M155 235l18 18M173 235l-18 18M227 235l18 18M245 235l-18 18" />
          <path d="M181 281q19-20 38 0" />
        </svg>
      </div>
    </>
  )
}

/**
 * Un solo cuadro con una línea vertical: a la izquierda Local (sin IA), a la
 * derecha IA. Sin `after`, la IA falló.
 */
export function CompareSlider({ before, after }: { before: SketchPicture; after: SketchPicture | null }) {
  const sheet = after ?? before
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
      style={{ '--compare-ratio': sheet.width / sheet.height, '--compare-split': `${split}%` } as CSSProperties}
    >
      <div className="compare-titles" aria-hidden="true">
        <span>Local</span>
        <span>
          <svg className="compare-ia" viewBox="0 0 148 73" fill="currentColor" fillRule="evenodd">
            <path d="M0 0H70V12H42V61H70V73H0V61H28V12H0Z" />
            <path d="M78 73L104 0H122L148 73H133L127.3 56H98.7L93 73ZM113 14L102.5 44.5H123.5Z" />
          </svg>
        </span>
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
        {after ? (
          <img className="compare-after" src={after.image} alt="Retrato con IA" draggable={false} />
        ) : (
          <FailedSheet before={before} />
        )}
        <div className="compare-before" style={{ height: `${(sheet.captionTop / sheet.height) * 100}%` }}>
          <img
            src={before.image}
            alt="Retrato local"
            draggable={false}
            style={after ? placeBefore(before, after) : { width: '100%' }}
          />
        </div>
        <div
          className="compare-line"
          role="slider"
          tabIndex={0}
          aria-label="Comparar Local e IA"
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
