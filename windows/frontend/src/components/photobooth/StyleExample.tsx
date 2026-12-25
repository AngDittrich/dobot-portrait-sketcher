import type { ReactNode } from 'react'
import { DRAWING_STYLES } from '../../lib/drawingStyles'
import type { DrawingStyleId } from '../../lib/drawingStyles'
import { traitSlots } from '../../lib/traits'
import type { TraitSelection } from '../../lib/traits'

/** Tamaño de los ejemplos que hizo la IA, uno por rasgo y estilo. */
const WIDTH = 900
const HEIGHT = 1200
const HEADROOM = 240

/**
 * Dónde quedó la cara en cada profesión: x, y y escala que llevan un accesorio
 * dibujado sobre la muestra (1024 x 1024) a los ojos de ese ejemplo.
 */
const FACES: Record<DrawingStyleId, Record<string, [number, number, number]>> = {
  retrato: {
    chef: [-100, 137, 1.054],
    medico: [-95, -12, 1.088],
    astronauta: [-94, 95, 1.051],
    musico: [-194, -25, 1.225],
    piloto: [-148, 49, 1.153],
    bombero: [-145, 42, 1.148],
    cientifico: [-152, -38, 1.173],
    artista: [-96, 71, 1.08],
  },
  anime: {
    chef: [-88, 152, 1.055],
    medico: [-89, 31, 1.063],
    astronauta: [-100, 103, 1.102],
    musico: [-148, 16, 1.189],
    piloto: [-100, 90, 1.079],
    bombero: [-116, 59, 1.132],
    cientifico: [-72, 27, 1.02],
    artista: [-155, 75, 1.177],
  },
}

const SHIRT_COLLAR = (
  <>
    <path d="M345 684L300 712L420 860L518 790Z" />
    <path d="M690 684L735 712L615 860L518 790Z" />
  </>
)

/**
 * Accesorios a línea, para ponerlos encima de una profesión: hacer con la IA
 * cada pareja serían decenas de consultas. Solos, van en su propio ejemplo.
 */
const ACCESSORIES: Record<string, ReactNode> = {
  sombrero: (
    <>
      <path d="M322 110C322-70 390-170 512-124C634-170 702-70 702 110Z" />
      <path d="M322 40Q512-10 702 40" fill="none" />
      <path d="M110 96C300 130 724 130 914 96C880 200 690 196 512 190C334 196 144 200 110 96Z" />
    </>
  ),
  gorra: (
    <>
      <path d="M286 150C272-50 400-110 512-110C640-110 752-50 740 150Z" />
      <path d="M512-110V96M400-88C362-30 350 40 352 110M624-88C662-30 674 40 672 110" fill="none" />
      <path d="M284 150Q512 50 742 150Q780 232 704 224Q512 158 320 224Q246 232 284 150Z" />
      <ellipse cx="512" cy="-112" rx="24" ry="11" />
    </>
  ),
  corona: (
    <>
      <path d="M300 136L262-90L400 4L512-150L624 4L762-90L726 136Q512 84 300 136Z" />
      <path d="M292 82Q512 30 734 82" fill="none" />
      <circle cx="262" cy="-104" r="16" />
      <circle cx="512" cy="-166" r="16" />
      <circle cx="762" cy="-104" r="16" />
      <path d="M512-50L540-14L512 22L484-14Z" />
    </>
  ),
  lentes: (
    <g fill="none">
      <circle cx="428" cy="350" r="66" />
      <circle cx="592" cy="350" r="66" />
      <path d="M494 340Q510 326 526 340M362 344L300 332M658 344L724 332" />
    </g>
  ),
  mono: (
    <>
      {SHIRT_COLLAR}
      <path d="M518 806L390 742Q372 806 390 874Z" />
      <path d="M518 806L646 742Q664 806 646 874Z" />
      <rect x="490" y="778" width="56" height="58" rx="14" />
    </>
  ),
  flor: (
    <g transform="translate(744 318) scale(0.7)">
      {[0, 72, 144, 216, 288].map((turn) => (
        <ellipse key={turn} cx="0" cy="-46" rx="33" ry="40" transform={`rotate(${turn})`} />
      ))}
      <circle r="22" />
    </g>
  ),
  aretes: (
    <g fill="none">
      <circle cx="326" cy="490" r="14" />
      <circle cx="708" cy="480" r="14" />
    </g>
  ),
  diadema: (
    <>
      <path d="M278 226C300 10 726 10 750 226L716 236C684 74 344 74 312 236Z" />
      <path d="M640 72L566 34V122ZM640 72L714 50V136Z" />
      <circle cx="640" cy="76" r="15" />
    </>
  ),
}

interface StyleExampleProps {
  styleId: DrawingStyleId
  traits: TraitSelection
}

/** Ejemplo de lo elegido, ya guardado: no consulta a la IA. */
export function StyleExample({ styleId, traits }: StyleExampleProps) {
  const { profession, accessory } = traits
  const style = DRAWING_STYLES.find((item) => item.id === styleId) ?? DRAWING_STYLES[0]
  const face = profession && accessory ? FACES[style.id][profession] : undefined
  // La IA encuadró sin sombrero: se abre el cuadro para que quepa el que se pone encima.
  const room = face && accessory && traitSlots(accessory).includes('head') ? HEADROOM : 0
  const width = WIDTH * (1 + room / HEIGHT)
  return (
    <svg
      viewBox={`${(WIDTH - width) / 2} ${-room} ${width} ${HEIGHT + room}`}
      className="booth-style-photo booth-style-photo--example"
      role="img"
      aria-label={`Ejemplo de ${style.label}`}
    >
      <image
        href={`/ejemplos/${style.id}/${profession ?? accessory ?? 'base'}.webp`}
        width={WIDTH}
        height={HEIGHT}
      />
      {accessory && face && (
        <g
          transform={`translate(${face[0]} ${face[1]}) scale(${face[2]})`}
          fill="#fff"
          stroke="#111"
          strokeWidth="4"
          strokeLinejoin="round"
          strokeLinecap="round"
        >
          {ACCESSORIES[accessory]}
        </g>
      )}
    </svg>
  )
}
