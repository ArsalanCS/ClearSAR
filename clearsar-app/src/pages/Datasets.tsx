import { useCallback, useEffect, useRef, useState } from 'react'
import { Dataset, DatasetSplit, deleteDataset, getDataset, listDatasets, updateDataset, uploadDataset } from '../api'

// UC-09 Manage Dataset — upload, validate, edit and remove paired SAR/optical datasets.

const STATUS_CLS: Record<Dataset['status'], string> = { processing: 'warn', ready: 'ok', invalid: 'bad' }

export default function Datasets() {
  const [items, setItems] = useState<Dataset[]>([])
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [source, setSource] = useState('SEN12MS')
  const [split, setSplit] = useState<DatasetSplit>('test')
  const [progress, setProgress] = useState<number | null>(null)
  const [open, setOpen] = useState<Dataset | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  const load = useCallback(async () => {
    try { setItems(await listDatasets()); setError(null) }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not load datasets') }
  }, [])

  useEffect(() => { load() }, [load])

  // poll while any dataset is still being validated
  useEffect(() => {
    if (!items.some(d => d.status === 'processing')) return
    const t = setTimeout(load, 1500)
    return () => clearTimeout(t)
  }, [items, load])

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!file) return
    if (!file.name.toLowerCase().endsWith('.zip')) { setError('Upload a .zip archive'); return }
    setError(null); setNotice(null); setProgress(0)
    try {
      const d = await uploadDataset(file, { name: name || file.name.replace(/\.zip$/i, ''), description, source, split }, setProgress)
      setNotice(`“${d.name}” uploaded. Validating image pairs…`)
      setFile(null); setName(''); setDescription('')
      if (fileRef.current) fileRef.current.value = ''
      load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed')
    } finally {
      setProgress(null)
    }
  }

  const remove = async (d: Dataset) => {
    if (!confirm(`Delete dataset “${d.name}” and its ${d.num_pairs} image pairs?`)) return
    try { await deleteDataset(d.id); setOpen(null); load() }
    catch (e) { setError(e instanceof Error ? e.message : 'Delete failed') }
  }

  const changeSplit = async (d: Dataset, s: DatasetSplit) => {
    try { await updateDataset(d.id, { split: s }); load() }
    catch (e) { setError(e instanceof Error ? e.message : 'Update failed') }
  }

  const details = async (d: Dataset) => {
    try { setOpen(await getDataset(d.id)) } catch { setOpen(d) }
  }

  return (
    <section className="page on" id="p-datasets">
      <div className="ph">
        <div>
          <h1>Datasets</h1>
          <p>Paired SAR / optical images (e.g. SEN12MS) used to evaluate and improve the model. Each pair is checked for a match and for readable images before it is stored.</p>
        </div>
      </div>

      {error && <div className="alert danger">{error}</div>}
      {notice && <div className="alert ok">{notice}</div>}

      <div className="admin-grid ds-grid">
        <form className="chart-card" onSubmit={submit}>
          <h4>Upload dataset</h4>
          <label className="field">
            <span>Archive (.zip)</span>
            <input ref={fileRef} type="file" accept=".zip" required onChange={e => setFile(e.target.files?.[0] ?? null)} />
          </label>
          <label className="field"><span>Name</span>
            <input value={name} onChange={e => setName(e.target.value)} placeholder={file?.name.replace(/\.zip$/i, '') ?? 'SEN12MS spring test'} />
          </label>
          <div className="field-row">
            <label className="field"><span>Source</span>
              <input value={source} onChange={e => setSource(e.target.value)} />
            </label>
            <label className="field"><span>Split</span>
              <select value={split} onChange={e => setSplit(e.target.value as DatasetSplit)}>
                <option value="test">Test</option><option value="val">Validation</option><option value="train">Train</option>
              </select>
            </label>
          </div>
          <label className="field"><span>Description</span>
            <textarea rows={2} value={description} onChange={e => setDescription(e.target.value)} />
          </label>
          {progress != null && <div className="progress"><div style={{ width: `${progress}%` }} /><span>{progress}%</span></div>}
          <button className="btn primary" disabled={!file || progress != null}>{progress != null ? 'Uploading…' : 'Upload & validate'}</button>
          <p className="eval-foot">
            Layout: <code>sar/</code> and <code>optical/</code> folders with matching file names
            (also <code>s1/</code>/<code>s2/</code>, or SEN12MS names like <code>…_s1_12_p30.png</code> ↔ <code>…_s2_12_p30.png</code>).
            PNG, JPEG or single/3-band TIFF.
          </p>
        </form>

        <div className="chart-card">
          <h4>Stored datasets</h4>
          {items.length === 0 ? <p className="muted">No datasets yet.</p> : (
            <table className="eval-table">
              <thead><tr><th>Name</th><th>Status</th><th>Pairs</th><th>Split</th><th>Size</th><th /></tr></thead>
              <tbody>
                {items.map(d => (
                  <tr key={d.id}>
                    <td><a className="link" onClick={() => details(d)}>{d.name}</a>
                      <div className="eval-note">{d.source} · {new Date(d.created_at).toLocaleDateString()}</div></td>
                    <td><span className={`chip ${STATUS_CLS[d.status]}`}>{d.status}</span></td>
                    <td>{d.num_pairs}{d.skipped > 0 && <div className="eval-note">{d.skipped} skipped</div>}</td>
                    <td>
                      <select className="mini" value={d.split} onChange={e => changeSplit(d, e.target.value as DatasetSplit)}>
                        <option value="test">test</option><option value="val">val</option><option value="train">train</option>
                      </select>
                    </td>
                    <td>{d.size_mb} MB</td>
                    <td><button className="btn small danger" onClick={() => remove(d)}>Delete</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {open && (
        <div className="chart-card">
          <h4>{open.name} · validation report</h4>
          {open.error && <div className="alert danger">{open.error}</div>}
          <p className="muted">{open.description ?? 'No description.'}</p>
          <p><b>{open.num_pairs}</b> valid pairs stored · <b>{open.skipped}</b> files skipped</p>
          {open.sample_pairs && open.sample_pairs.length > 0 && (
            <p className="eval-note">Pairs: {open.sample_pairs.join(', ')}{open.num_pairs > open.sample_pairs.length ? ', …' : ''}</p>
          )}
          {open.report?.skipped?.length ? (
            <ul className="report-list">{open.report.skipped.map(s => <li key={s}>{s}</li>)}</ul>
          ) : null}
          <button className="btn" onClick={() => setOpen(null)}>Close</button>
        </div>
      )}
    </section>
  )
}
