import type { RobotJob } from '../../hooks/usePhotobooth'

/** Avance del dibujo y tiempo que falta. Qué está haciendo lo dice el título. */

interface RobotStatusProps {
  job: RobotJob | null
}

function clock(seconds: number): string {
  const total = Math.max(0, Math.round(seconds))
  return `${Math.floor(total / 60)}:${(total % 60).toString().padStart(2, '0')}`
}

export function RobotStatus({ job }: RobotStatusProps) {
  if (!job) return null

  const percent = Math.round(Math.min(1, Math.max(0, job.progress)) * 100)

  return (
    <div className={`robot-status robot-status--${job.status}`} role="status">
      <div className="robot-status-head">
        <span className="robot-status-label">{percent}%</span>
        {job.status === 'drawing' && job.etaSeconds > 0 && (
          <span className="robot-status-value">Faltan {clock(job.etaSeconds)}</span>
        )}
      </div>
      <div className="robot-status-track" aria-hidden="true">
        <div className="robot-status-fill" style={{ width: `${percent}%` }} />
      </div>
    </div>
  )
}
