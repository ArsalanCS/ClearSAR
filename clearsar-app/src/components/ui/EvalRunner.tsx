import { useCallback, useEffect, useState } from 'react'
import {
  addBaseline, Baseline, Dataset, deleteBaseline, EvalRun, getEvaluation, listBaselines, listDatasets,
  listEvaluations, startEvaluation,
} from '../../api'

// UC-08 Evaluate Model — run the deployed model on a stored dataset, score PSNR / SSIM against
// the real optical images, and compare with baseline models (e.g. a GAN).

const f = (v: number | null | undefined, d: number) => (v == null ? '—' : v.toFixed(d))

export default function EvalRunner() {
  const [datasets, setDatasets] = useState<Dataset[]>([])
  const [runs, setRuns] = useState<EvalRun[]>([])
  const [baselines, setBaselines] = useState<Baseline[]>([])
  const [datasetId, setDatasetId] = useState<number | ''>('')
  const [samples, setSamples] = useState(50)
  const [selected, setSelected] = useState<EvalRun | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [bl, setBl] = useState({ name: '', kind: 'GAN', psnr: '', ssim: '', notes: '' })

  const load = useCallback(async () => {
    try {
      const [d, r, b] = await Promise.all([listDatasets(), listEvaluations(), listBaselines()])
      setDatasets(d.filter(x => x.status === 'ready'))
      setRuns(r)
      setBaselines(b)
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load evaluations')
    }
  }, [])

  useEffect(() => { load() }, [load])

  const active = runs.find(r => r.status === 'queued' || r.status === 'running')
  useEffect(() => {
    if (!active) return
    const t = setTimeout(load, 2000)
    return () => clearTimeout(t)
  }, [active, runs, load])

  const latest = runs.find(r => r.status === 'completed')

  const run = async () => {
    if (datasetId === '') return
    try { await startEvaluation(datasetId, samples); load() }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not start evaluation') }
  }

  const saveBaseline = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      await addBaseline({
        name: bl.name, kind: bl.kind, notes: bl.notes || null, source_url: null, lpips: null, fid: null,
        psnr: bl.psnr === '' ? null : Number(bl.psnr), ssim: bl.ssim === '' ? null : Number(bl.ssim),
      })
      setBl({ name: '', kind: 'GAN', psnr: '', ssim: '', notes: '' })
      load()
    } catch (err) { setError(err instanceof Error ? err.message : 'Could not save baseline') }
  }

  const ds = datasets.find(d => d.id === datasetId)

  return (
    <div className="eval-runner">
      <h2 className="sec-title">Run evaluation <span className="chip">admin</span></h2>
      {error && <div className="alert danger">{error}</div>}

      <div className="admin-grid eval-grid">
        <div className="chart-card">
          <h4>New evaluation</h4>
          {datasets.length === 0 ? (
            <p className="muted">No ready dataset. Upload one on the Datasets page first.</p>
          ) : (
            <>
              <label className="field"><span>Dataset</span>
                <select value={datasetId} onChange={e => setDatasetId(e.target.value === '' ? '' : Number(e.target.value))}>
                  <option value="">Choose a dataset…</option>
                  {datasets.map(d => <option key={d.id} value={d.id}>{d.name} · {d.num_pairs} pairs ({d.split})</option>)}
                </select>
              </label>
              <label className="field"><span>Samples{ds ? ` (max ${ds.num_pairs})` : ''}</span>
                <input type="number" min={1} max={ds?.num_pairs ?? 5000} value={samples}
                       onChange={e => setSamples(Math.max(1, Number(e.target.value)))} />
              </label>
              <button className="btn primary" disabled={datasetId === '' || !!active} onClick={run}>
                {active ? 'Evaluation running…' : 'Run evaluation'}
              </button>
            </>
          )}
          {active && (
            <div className="progress" style={{ marginTop: 14 }}>
              <div style={{ width: `${active.num_samples ? (100 * active.done_samples) / active.num_samples : 0}%` }} />
              <span>{active.done_samples} / {active.num_samples} scenes</span>
            </div>
          )}
        </div>

        <div className="chart-card">
          <h4>Latest run vs baselines</h4>
          <table className="eval-table">
            <thead><tr><th>Model</th><th>PSNR ↑</th><th>SSIM ↑</th></tr></thead>
            <tbody>
              {latest && (
                <tr className="on">
                  <td>{latest.model_name}<span className="eval-tag">this run</span>
                    <div className="eval-note">{latest.dataset_name ?? 'deleted dataset'} · {latest.num_samples} scenes</div></td>
                  <td>{f(latest.psnr, 2)} dB</td><td>{f(latest.ssim, 3)}</td>
                </tr>
              )}
              {baselines.map(b => {
                const dp = latest?.psnr != null && b.psnr != null ? latest.psnr - b.psnr : null
                const dsm = latest?.ssim != null && b.ssim != null ? latest.ssim - b.ssim : null
                return (
                  <tr key={b.id}>
                    <td>{b.name} <span className="eval-note-inline">{b.kind}</span>
                      {b.notes && <div className="eval-note">{b.notes}</div>}</td>
                    <td>{f(b.psnr, 2)}{dp != null && <span className={dp >= 0 ? 'up' : 'down'}> {dp >= 0 ? '+' : '−'}{Math.abs(dp).toFixed(2)}</span>}</td>
                    <td>{f(b.ssim, 3)}{dsm != null && <span className={dsm >= 0 ? 'up' : 'down'}> {dsm >= 0 ? '+' : '−'}{Math.abs(dsm).toFixed(3)}</span>}
                      <button className="icon-btn" title="Remove baseline" onClick={() => deleteBaseline(b.id).then(load)}>×</button></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          <p className="eval-foot">{latest
            ? 'Green / red figures: this run minus the baseline (positive means the deployed model scores higher).'
            : 'Run an evaluation to compare the deployed model against these baselines.'}</p>

          <form className="baseline-form" onSubmit={saveBaseline}>
            <input required placeholder="Baseline name (e.g. Pix2Pix GAN)" value={bl.name} onChange={e => setBl({ ...bl, name: e.target.value })} />
            <select value={bl.kind} onChange={e => setBl({ ...bl, kind: e.target.value })}>
              <option>GAN</option><option>diffusion</option><option>other</option>
            </select>
            <input type="number" step="any" placeholder="PSNR (dB)" value={bl.psnr} onChange={e => setBl({ ...bl, psnr: e.target.value })} />
            <input type="number" step="any" placeholder="SSIM (0-1)" value={bl.ssim} onChange={e => setBl({ ...bl, ssim: e.target.value })} />
            <button className="btn small">Add baseline</button>
          </form>
        </div>
      </div>

      <div className="chart-card">
        <h4>Evaluation history</h4>
        {runs.length === 0 ? <p className="muted">No evaluations yet.</p> : (
          <table className="eval-table">
            <thead><tr><th>#</th><th>Dataset</th><th>Status</th><th>Scenes</th><th>PSNR</th><th>SSIM</th><th>Per scene</th><th>Date</th></tr></thead>
            <tbody>
              {runs.map(r => (
                <tr key={r.id} className="clickable" onClick={() => getEvaluation(r.id).then(setSelected)}>
                  <td>{r.id}</td>
                  <td>{r.dataset_name ?? '—'}<div className="eval-note">{r.model_name} · {r.inference_mode}</div></td>
                  <td><span className={`chip ${r.status === 'completed' ? 'ok' : r.status === 'failed' ? 'bad' : 'warn'}`}>{r.status}</span>
                    {r.error && <div className="eval-note err-cell">{r.error}</div>}</td>
                  <td>{r.done_samples}/{r.num_samples}</td>
                  <td>{f(r.psnr, 2)}{r.psnr_std != null && <span className="eval-note-inline"> ±{r.psnr_std.toFixed(2)}</span>}</td>
                  <td>{f(r.ssim, 3)}{r.ssim_std != null && <span className="eval-note-inline"> ±{r.ssim_std.toFixed(3)}</span>}</td>
                  <td>{r.avg_inference_s == null ? '—' : `${r.avg_inference_s}s`}</td>
                  <td>{new Date(r.created_at).toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {selected?.samples && selected.samples.length > 0 && (
        <div className="chart-card">
          <h4>Run #{selected.id} · per-scene scores</h4>
          <table className="eval-table">
            <thead><tr><th>Scene</th><th>PSNR</th><th>SSIM</th><th>Time</th></tr></thead>
            <tbody>
              {selected.samples.map(s => (
                <tr key={s.name}><td>{s.name}</td><td>{s.psnr.toFixed(2)}</td><td>{s.ssim.toFixed(3)}</td><td>{s.seconds}s</td></tr>
              ))}
            </tbody>
          </table>
          <button className="btn" onClick={() => setSelected(null)}>Close</button>
        </div>
      )}
    </div>
  )
}
