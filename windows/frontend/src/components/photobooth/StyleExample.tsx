import { DRAWING_STYLES } from '../../lib/drawingStyles'
import type { DrawingStyleId } from '../../lib/drawingStyles'
import { selectedTraitIds } from '../../lib/traits'
import type { TraitSelection } from '../../lib/traits'

interface StyleExampleProps {
  styleId: DrawingStyleId
  traits: TraitSelection
}

/**
 * Ejemplo de lo elegido, ya guardado: no consulta a la IA. Hay un archivo por
 * rasgo y uno por cada pareja que se puede elegir (`medico-gorra.webp`).
 */
export function StyleExample({ styleId, traits }: StyleExampleProps) {
  const style = DRAWING_STYLES.find((item) => item.id === styleId) ?? DRAWING_STYLES[0]
  const name = selectedTraitIds(traits).join('-') || 'base'
  return (
    <img
      src={`/ejemplos/${style.id}/${name}.webp`}
      width={900}
      height={1200}
      alt={`Ejemplo de ${style.label}`}
      className="booth-style-photo booth-style-photo--example"
    />
  )
}
