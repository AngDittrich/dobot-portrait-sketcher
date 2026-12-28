import type { AdminActivity } from '../../lib/api'
import { ProviderCard } from './ProviderCard'
import { ServerCard } from './ServerCard'

/** Ruta, modelo y respaldo del boceto. El registro del servidor va detrás del PIN. */
export function AiSection({ activity, token }: { activity: AdminActivity | null; token: string }) {
  if (!activity) {
    return (
      <div className="admin-section">
        <p className="admin-empty">Leyendo el proveedor…</p>
      </div>
    )
  }

  return (
    <div className="admin-section admin-grid">
      <ProviderCard provider={activity.provider} />
      <ServerCard token={token} />
    </div>
  )
}
