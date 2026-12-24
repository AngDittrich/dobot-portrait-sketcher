import { DRAWING_STYLES } from '../../lib/drawingStyles'
import type { DrawingStyleId } from '../../lib/drawingStyles'
import type { StyleSketches } from '../../lib/sketch'
import { FailMark } from '../FailMark'

interface StylePickerProps {
  styleId: DrawingStyleId
  /** Los retratos ya hechos, uno por estilo. */
  sketches: StyleSketches
  /** El que se ve en grande. */
  preview: string
  onStyle: (id: DrawingStyleId) => void
}

/** El retrato ya hecho y los dos estilos: al tocar uno se ve en grande. */
export function StylePicker({ styleId, sketches, preview, onStyle }: StylePickerProps) {
  const failed = Object.values(sketches).some((sketch) => !sketch.ai)

  return (
    <div className="booth-style">
      <figure className="booth-style-card">
        <img src={preview} alt="Así queda tu retrato" className="booth-style-drawing" draggable={false} />
        {failed && <FailMark className="booth-style-fail" />}
      </figure>

      <div className="booth-style-panel" role="group" aria-label="Estilo del dibujo">
        {DRAWING_STYLES.map((style) => {
          const selected = styleId === style.id
          return (
            <button
              key={style.id}
              type="button"
              className={`booth-style-tile${selected ? ' is-on' : ''}`}
              aria-pressed={selected}
              onClick={() => onStyle(style.id)}
            >
              <span className="booth-style-tile-art">
                <img
                  src={failed ? style.sample : (sketches[style.id]?.image ?? style.sample)}
                  alt=""
                  draggable={false}
                />
              </span>
              <span className="booth-style-tile-label">{style.label}</span>
            </button>
          )
        })}
      </div>
    </div>
  )
}
