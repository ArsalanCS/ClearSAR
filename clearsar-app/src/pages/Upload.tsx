import { useState, useCallback, useRef } from 'react'
import { PageId } from '../types'
import { uploadScene, SEASONS, TERRAINS, PURPOSES, PURPOSE_LABELS, Season, Terrain, Purpose } from '../api'

interface Props {
  onNavigate: (page: PageId) => void
  onJobCreated: (jobId: string) => void
}

export default function Upload({ onNavigate, onJobCreated }: Props) {
  const [hover, setHover] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [season, setSeason] = useState<Season>('summer')
  const [terrain, setTerrain] = useState<Terrain>('temperate')
  const [purpose, setPurpose] = useState<Purpose>('general')
  const inputRef = useRef<HTMLInputElement>(null)
  const abortRef = useRef<AbortController | null>(null)

  const submit = useCallback(async (file: File) => {
    // UC-02 client-side pre-check (the server validates again)
    const ext = file.name.includes('.') ? file.name.split('.').pop()!.toLowerCase() : ''
    if (!['tif', 'tiff', 'png', 'jpg', 'jpeg'].includes(ext)) {
      setError(`Unsupported file type .${ext || '?'} (use GeoTIFF, PNG or JPEG)`)
      return
    }
    if (file.size > 50 * 1024 * 1024) { setError('File exceeds the 50 MB limit'); return }

    const ctrl = new AbortController()
    abortRef.current = ctrl
    setBusy(true)
    setError(null)
    try {
      const { job_id } = await uploadScene(file, season, terrain, purpose, ctrl.signal)
      onJobCreated(job_id)
      onNavigate('processing')
    } catch (e) {
      if (ctrl.signal.aborted) return
      setError(e instanceof Error ? e.message : 'Upload failed')
      setBusy(false)
    } finally {
      abortRef.current = null
    }
  }, [onJobCreated, onNavigate, season, terrain, purpose])

  // UC-01 alternative flow A1: user cancels upload -> back to the dashboard
  const cancel = useCallback(() => {
    abortRef.current?.abort()
    setBusy(false)
    if (inputRef.current) inputRef.current.value = ''
    onNavigate('dashboard')
  }, [onNavigate])

  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault()
    setHover(false)
    const file = e.dataTransfer.files?.[0]
    if (file) submit(file)
  }, [submit])

  const handleDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault()
    setHover(true)
  }, [])

  const openPicker = useCallback(() => inputRef.current?.click(), [])

  return (
    <section className="page on" id="p-upload">
      <input
        ref={inputRef}
        type="file"
        accept=".tif,.tiff,.png,.jpg,.jpeg"
        style={{ display: 'none' }}
        onChange={e => { const f = e.target.files?.[0]; if (f) submit(f) }}
      />
      <div className="ph">
        <div>
          <h1>Drop a SAR scene to begin.</h1>
          <p>Single-band SAR backscatter (e.g. Sentinel-1 VV) as GeoTIFF, PNG or JPEG. Scenes are resized to 256 × 256. Max 50 MB per file.</p>
        </div>
        <div className="ph-aside">
          {busy && <button className="btn" onClick={cancel}>Cancel</button>}
          <button className="btn primary" onClick={openPicker} disabled={busy}>
            {busy ? 'Uploading…' : 'Translate →'}
          </button>
        </div>
      </div>

      {error && (
        <div style={{
          border: '1px solid var(--danger)', color: 'var(--danger)',
          padding: '10px 14px', marginBottom: 16, fontFamily: "'Inter', system-ui, sans-serif",
          fontSize: 12, letterSpacing: '.1em',
        }}>
          ⚠ {error}
        </div>
      )}

      {/* Scene conditioning — the translation model's season/terrain text prompt */}
      <div className="cond-bar">
        <span className="cond-label">Scene conditioning</span>
        <label className="cond-field">
          Season
          <select className="cond-select" value={season} onChange={e => setSeason(e.target.value as Season)}>
            {SEASONS.map(s => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
        <label className="cond-field">
          Terrain
          <select className="cond-select" value={terrain} onChange={e => setTerrain(e.target.value as Terrain)}>
            {TERRAINS.map(t => <option key={t} value={t}>{t}</option>)}
          </select>
        </label>
        <label className="cond-field" title="Audience of the scene description written after translation">
          Description
          <select className="cond-select" value={purpose} onChange={e => setPurpose(e.target.value as Purpose)}>
            {PURPOSES.map(p => <option key={p} value={p}>{PURPOSE_LABELS[p]}</option>)}
          </select>
        </label>
        <span className="cond-preview">
          prompt: <b>a {season === 'fall' ? 'autumn' : season} satellite optical image of {terrain} terrain</b>
        </span>
      </div>

      <div className="dropzone-wrap">
        <div
          className={`dropzone${hover ? ' hover' : ''}`}
          onDragEnter={handleDragOver}
          onDragOver={handleDragOver}
          onDragLeave={() => setHover(false)}
          onDrop={handleDrop}
          onClick={openPicker}
        >
          {/* Decorative rings */}
          <svg
            className="rings"
            viewBox="0 0 500 500"
            preserveAspectRatio="xMidYMid slice"
          >
            <g fill="none" stroke="#cbd5e1" strokeWidth="1">
              <circle cx="250" cy="250" r="220" strokeDasharray="3 6"/>
              <circle cx="250" cy="250" r="160" strokeDasharray="3 6"/>
              <circle cx="250" cy="250" r="100"/>
            </g>
          </svg>

          <div className="plus">＋</div>
          <h3>{busy ? 'Uploading…' : 'Drop SAR file here'}</h3>
          <div className="sub">or click to browse</div>
          <div className="specs">
            <span className="chip"><span className="d" />TIFF · PNG · JPG</span>
            <span className="chip">SINGLE BAND</span>
            <span className="chip">→ 256²</span>
            <span className="chip">≤ 50 MB</span>
          </div>
          <button
            className="btn browse"
            onClick={e => { e.stopPropagation(); openPicker() }}
          >
            Browse files
          </button>
        </div>

        <div className="upload-side">
          <div className="panel-card">
            <h4>File requirements</h4>
            <div className="help-row">
              <span>Format</span>
              <span className="mono">.tif / .png / .jpg</span>
            </div>
            <div className="help-row">
              <span>Resolution</span>
              <span className="mono">resized to 256²</span>
            </div>
            <div className="help-row">
              <span>Bands</span>
              <span className="mono">single (VV)</span>
            </div>
            <div className="help-row">
              <span>Max size</span>
              <span className="mono">50 MB</span>
            </div>
            <div className="help-row">
              <span>Ground scale</span>
              <span className="mono">10 m / px</span>
            </div>
          </div>

          <div
            className="panel-card"
            style={{ background: 'var(--panel)', borderColor: 'var(--line-2)' }}
          >
            <h4 style={{ color: 'var(--accent)' }}>Processing time · Colab T4</h4>
            <div className="help-row">
              <span>Preprocess</span>
              <span className="mono">~1 s</span>
            </div>
            <div className="help-row">
              <span>Regressor (1 UNet pass)</span>
              <span className="mono">&lt;1 s</span>
            </div>
            <div className="help-row">
              <span>Qwen2.5-VL summary</span>
              <span className="mono">~8 s</span>
            </div>
            <div className="help-row" style={{ color: 'var(--accent)' }}>
              <span><b>End-to-end</b></span>
              <span className="mono">~10 s</span>
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}
