import { useEffect, useState } from 'react'
import { adminServer, enrollAdminServer, saveAdminServerUrl } from '../../lib/api'

/** Registro de la cabina en PhotoBootServer. Detrás del PIN del panel. */
export function ServerCard({ token }: { token: string }) {
  const [baseUrl, setBaseUrl] = useState('')
  const [deviceId, setDeviceId] = useState('')
  const [enrolled, setEnrolled] = useState(false)
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [loaded, setLoaded] = useState(false)

  useEffect(() => {
    let stop = false
    adminServer(token)
      .then((server) => {
        if (stop) return
        setBaseUrl(server.base_url)
        setDeviceId(server.device_id)
        setEnrolled(server.enrolled)
        setLoaded(true)
      })
      .catch((reason: unknown) => {
        if (!stop) setError(reason instanceof Error ? reason.message : 'No se pudo leer el servidor')
      })
    return () => {
      stop = true
    }
  }, [token])

  async function saveUrl() {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const server = await saveAdminServerUrl(token, baseUrl)
      setBaseUrl(server.base_url)
      setDeviceId(server.device_id)
      setEnrolled(server.enrolled)
      setNotice('URL guardada.')
    } catch (reason) {
      setError(explain(reason, 'No se pudo guardar la URL'))
    } finally {
      setBusy(false)
    }
  }

  async function enroll() {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await saveAdminServerUrl(token, baseUrl)
      const server = await enrollAdminServer(token, password)
      setDeviceId(server.device_id)
      setEnrolled(server.enrolled)
      setPassword('')
      setNotice('')
    } catch (reason) {
      setError(explain(reason, 'No se pudo registrar'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="admin-card">
      <h3>Servidor</h3>
      <p className="admin-card-note">
        La contraseña es la misma de los tótems. Se envía una vez y no se guarda en la cabina.
      </p>
      <div className="admin-fields admin-server-fields">
        <label>
          URL
          <input value={baseUrl} onChange={(event) => setBaseUrl(event.target.value)} disabled={!loaded || busy} />
        </label>
      </div>
      <div className="admin-card-actions">
        <button type="button" onClick={() => void saveUrl()} disabled={!loaded || busy || !baseUrl.trim()}>
          Guardar URL
        </button>
      </div>
      {enrolled ? (
        <p className="admin-card-note">Registrada como {deviceId}.</p>
      ) : (
        <>
          <div className="admin-fields admin-server-fields">
            <label>
              Contraseña
              <input
                type="password"
                autoComplete="off"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                disabled={busy}
              />
            </label>
          </div>
          <div className="admin-card-actions">
            <button type="button" onClick={() => void enroll()} disabled={busy || password.length < 8}>
              Registrar cabina
            </button>
          </div>
        </>
      )}
      {notice && <p className="admin-card-note">{notice}</p>}
      {error && <p className="admin-card-note">{error}</p>}
    </section>
  )
}

function explain(reason: unknown, fallback: string): string {
  if (!(reason instanceof Error)) return fallback
  const detail = reason.message.match(/"detail"\s*:\s*"([^"]+)"/)
  return detail?.[1] || reason.message || fallback
}
