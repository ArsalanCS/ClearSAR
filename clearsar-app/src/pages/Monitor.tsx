import { useCallback, useEffect, useState } from 'react'
import { AdminStats, getStats } from '../api'

// UC-07 Monitor Performance — admin dashboard of processing speed, outcomes and system status.

const fmtS = (v: number | null | undefined) => (v == null ? '—' : `${v.toFixed(v < 10 ? 2 : 1)} s`)

function uptime(s: number) {
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60)
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`
}

function Daily({ rows }: { rows: AdminStats['daily'] }) {
  const max = Math.max(1, ...rows.map(r => r.completed + r.failed))
  return (
    <div className="daily">
      {rows.map(r => (
        <div className="day" key={r.date} title={`${r.date}: ${r.completed} completed, ${r.failed} failed`}>
          <div className="stack">
            <div className="seg fail" style={{ height: `${(r.failed / max) * 100}%` }} />
            <div className="seg ok" style={{ height: `${(r.completed / max) * 100}%` }} />
          </div>
          <span>{r.date.slice(8)}</span>
        </div>
      ))}
    </div>
  )
}

export default function Monitor() {
  const [s, setS] = useState<AdminStats | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      setS(await getStats())
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Monitoring service unavailable')
    }
  }, [])

  useEffect(() => {
    load()
    const t = setInterval(load, 10_000)  // live refresh
    return () => clearInterval(t)
  }, [load])

  const sys = s?.system
  return (
    <section className="page on" id="p-monitor">
      <div className="ph">
        <div>
          <h1>System monitor</h1>
          <p>Processing speed, job outcomes and server status, refreshed every 10 seconds from the job database.</p>
        </div>
        <div className="ph-aside">
          <span className={`chip ${error ? 'bad' : 'ok'}`}><span className="d" />{error ? 'UNREACHABLE' : 'OPERATIONAL'}</span>
          <button className="btn" onClick={load}>Refresh</button>
        </div>
      </div>

      {error && <div className="alert danger">Server unavailable: {error}</div>}

      {s && sys && (
        <>
          <div className="kpis">
            <div className="kpi">
              <div className="lbl">Jobs processed</div>
              <div className="v">{s.jobs.total}</div>
              <div className="d">{s.jobs.last_24h} in the last 24 h</div>
            </div>
            <div className="kpi">
              <div className="lbl">Success rate</div>
              <div className="v">{s.jobs.success_rate == null ? '—' : `${s.jobs.success_rate}%`}</div>
              <div className="d">{s.jobs.completed} completed · {s.jobs.failed} failed</div>
            </div>
            <div className="kpi">
              <div className="lbl">Avg. processing</div>
              <div className="v">{fmtS(s.processing_s.avg)}</div>
              <div className="d">p95 {fmtS(s.processing_s.p95)} · median {fmtS(s.processing_s.p50)}</div>
            </div>
            <div className="kpi">
              <div className="lbl">Queue now</div>
              <div className="v">{s.jobs.running + s.jobs.queued}</div>
              <div className="d">{s.jobs.running} running · {s.jobs.queued} queued · {s.jobs.retried} retried</div>
            </div>
          </div>

          <div className="admin-grid eval-grid">
            <div className="chart-card">
              <h4>Jobs per day · last 14 days</h4>
              <Daily rows={s.daily} />
              <div className="chart-legend">
                <div className="l"><span className="sw" style={{ background: 'var(--accent)' }} />Completed</div>
                <div className="l"><span className="sw" style={{ background: 'var(--danger)' }} />Failed</div>
              </div>
            </div>

            <div className="chart-card">
              <h4>System status</h4>
              <table className="eval-table kv">
                <tbody>
                  <tr><td>Uptime</td><td>{uptime(sys.uptime_s)}</td></tr>
                  <tr><td>Model</td><td>{sys.model ?? '—'} · {sys.method ?? '—'}{sys.steps ? ` · ${sys.steps} pass` : ''}</td></tr>
                  <tr><td>Inference</td><td>{sys.inference_mode} · description {sys.describe_mode}</td></tr>
                  <tr><td>GPU</td><td>{sys.gpu.available
                    ? `${sys.gpu.name} · ${sys.gpu.memory_used_mb} / ${sys.gpu.memory_total_mb} MB`
                    : sys.gpu.note ?? 'not available'}</td></tr>
                  <tr><td>Database</td><td>{sys.database}</td></tr>
                  <tr><td>Process memory</td><td>{sys.process_memory_mb == null ? '—' : `${sys.process_memory_mb} MB`}</td></tr>
                  <tr><td>Storage</td><td>{sys.storage_mb} MB used · {sys.disk_free_gb} / {sys.disk_total_gb} GB free</td></tr>
                  <tr><td>Retry policy</td><td>{sys.max_attempts} attempts · {sys.translate_timeout_s}s timeout</td></tr>
                </tbody>
              </table>
            </div>
          </div>

          <div className="admin-grid eval-grid">
            <div className="chart-card">
              <h4>Scene description</h4>
              <table className="eval-table kv">
                <tbody>
                  <tr><td>Avg. time</td><td>{fmtS(s.description_s.avg)}</td></tr>
                  <tr><td>p95 time</td><td>{fmtS(s.description_s.p95)}</td></tr>
                  {Object.entries(s.description_s.engines).map(([k, v]) => (
                    <tr key={k}><td>Engine · {k === 'vlm' ? 'Qwen VLM' : k}</td><td>{v}</td></tr>
                  ))}
                  <tr><td>Failed</td><td>{s.description_s.failed}</td></tr>
                  <tr><td>Datasets · evaluations</td><td>{s.datasets} · {s.evaluations}</td></tr>
                </tbody>
              </table>
            </div>

            <div className="chart-card">
              <h4>Recent failures</h4>
              {s.recent_failures.length === 0 ? <p className="muted">No failed jobs.</p> : (
                <table className="eval-table">
                  <thead><tr><th>Scene</th><th>Error</th><th>Tries</th></tr></thead>
                  <tbody>
                    {s.recent_failures.map(f => (
                      <tr key={f.job_id}>
                        <td>{f.filename}<div className="eval-note">{new Date(f.created_at).toLocaleString()}</div></td>
                        <td className="err-cell">{f.error ?? '—'}</td>
                        <td>{f.attempts}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </>
      )}
      {!s && !error && <p className="muted">Loading…</p>}
    </section>
  )
}
