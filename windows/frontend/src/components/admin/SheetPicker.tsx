import type { CSSProperties } from 'react'
import { RectangleHorizontal } from 'lucide-react'
import type { AdminSheet } from '../../lib/api'

const REACH_WIDTH_MM = 440
const REACH_DEPTH_MM = 240

/** Tamaño estándar de la hoja, a escala dentro de lo que alcanza el brazo. */
export function SheetPicker({
  papers,
  selectedId,
  onSelect,
  onMark,
  marking,
  markDisabled,
}: {
  papers: AdminSheet[]
  selectedId: string
  onSelect: (id: string) => void
  onMark: () => void
  marking: boolean
  markDisabled: boolean
}) {
  const selected = papers.find((paper) => paper.id === selectedId) ?? papers[0]
  return (
    <div className="admin-sheet-picker">
      <div className="admin-sheet-stage">
        <div
          className="admin-sheet-page"
          style={{
            width: `${(selected.width_mm / REACH_WIDTH_MM) * 100}%`,
            height: `${(selected.height_mm / REACH_DEPTH_MM) * 100}%`,
          }}
        >
          <span
            className="admin-sheet-draw"
            style={{
              width: `${(selected.draw_width_mm / selected.width_mm) * 100}%`,
              height: `${(selected.draw_height_mm / selected.height_mm) * 100}%`,
            }}
          />
        </div>
      </div>
      <p className="admin-sheet-caption">
        Alcance {REACH_WIDTH_MM}×{REACH_DEPTH_MM} mm · {selected.label} a escala · retrato{' '}
        {Math.round(selected.draw_width_mm)}×{Math.round(selected.draw_height_mm)} mm
      </p>
      <div className="admin-sheet-row" role="group" aria-label="Tamaño de hoja">
        {papers.map((paper) => (
          <button
            key={paper.id}
            type="button"
            className="admin-sheet-pick"
            aria-pressed={paper.id === selected.id}
            disabled={!paper.fits}
            title={paper.reason || `${paper.width_mm} × ${paper.height_mm} mm, lado largo a lo ancho`}
            onClick={() => onSelect(paper.id)}
            style={{ '--w': paper.width_mm, '--h': paper.height_mm } as CSSProperties}
          >
            <span className="admin-sheet-pick-page" />
            <span className="admin-sheet-pick-name">{paper.label}</span>
          </button>
        ))}
      </div>
      <button
        type="button"
        className="admin-press admin-sheet-mark"
        disabled={markDisabled || marking}
        title="Centra el tamaño estándar en las esquinas. Si la hoja medida es otra, este marco no cae sobre el papel."
        onClick={onMark}
      >
        <RectangleHorizontal size={16} aria-hidden="true" />
        {marking ? 'Marcando…' : `Marcar el marco de ${selected.label}`}
      </button>
      <p className="admin-sheet-caption">
        Centra {selected.label} en las esquinas. Si lo medido es otro tamaño, el marco queda corrido respecto al papel.
      </p>
    </div>
  )
}
