// API client for the ClearSAR FastAPI backend.
const API_BASE = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

export const apiUrl = (path: string) => `${API_BASE}${path}`

export type JobStatus = 'queued' | 'running' | 'completed' | 'failed'
export type Stage = 'ingest' | 'encode' | 'denoise' | 'decode' | 'done'

export interface JobCreated { job_id: string; status: JobStatus }

export interface JobState {
  job_id: string
  status: JobStatus
  stage: Stage
  progress: number
  filename: string
  error: string | null
  attempt?: number        // UC-03: translation retries
  max_attempts?: number
}

export interface Metrics { psnr: number | null; ssim: number | null; lpips: number | null }

export interface JobResult {
  job_id: string
  status: JobStatus
  filename: string
  sar_url: string
  optical_url: string
  metrics: Metrics
  ddim_steps: number | null
  img_size: number
  created_at: string
  elapsed_s: number | null
  purpose: Purpose
  description_status: DescriptionStatus
  season?: string | null
  terrain?: string | null
  model?: ModelInfo | null      // older servers omit it
}

export interface ModelInfo {
  name: string                  // checkpoint folder, e.g. regressor_v3_final
  repo: string
  method: 'regressor' | 'bridge' | 'mock' | null
  steps: number | null          // UNet passes per image
  label?: string | null
  fid?: number | null
  sam?: number | null
  cc?: number | null
}

export function modelSummary(r: Pick<JobResult, 'model' | 'ddim_steps'>): string {
  const m = r.model
  if (!m) return r.ddim_steps != null ? `${r.ddim_steps} steps` : 'SAR->optical model'
  const steps = m.steps ?? r.ddim_steps
  const how = m.method === 'regressor' ? `one-step regressor` : m.method === 'bridge' ? `${steps ?? 15}-step bridge`
    : m.method === 'mock' ? 'mock (no model)' : null
  return how ? `${m.name} · ${how}` : m.name
}

// Scene descriptions are written by Qwen2.5-VL; `vlm` carries the exact checkpoint id.
export const DESCRIBER = 'Qwen2.5-VL'
export const describerName = (vlm?: string | null) => (vlm ? vlm.split('/').pop()! : DESCRIBER)

export type DescriptionStatus = 'off' | 'pending' | 'running' | 'completed' | 'failed'
export type Confidence = 'high' | 'medium' | 'low'

export interface Claim { text: string; confidence: Confidence | null }
export interface DescriptionSection { name: string; body: string; claims: Claim[] }

export interface SceneDescription {
  job_id: string
  status: DescriptionStatus
  purpose: Purpose
  error: string | null
  engine: 'vlm' | 'facts' | null   // facts = measured SAR statistics only, no VLM
  vlm: string | null
  text: string | null
  sections: DescriptionSection[]
  reliability: string | null
  confidence: Partial<Record<Confidence, number>>
  warning: string | null
  sar_facts: string | null
  retried: boolean
  truncated: boolean
  fallback_reason: string | null
  elapsed_s: number | null
}

export interface SceneSummary {
  job_id: string
  filename: string
  sar_url?: string            // older servers omit it; fall back to /api/images/{id}/sar
  optical_url: string
  created_at: string
  metrics: Metrics
  season?: string | null
  terrain?: string | null
  description_status?: DescriptionStatus
}

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText
    try { detail = (await res.json()).detail ?? detail } catch { /* ignore */ }
    throw new Error(detail)
  }
  return res.json() as Promise<T>
}

export const SEASONS = ['spring', 'summer', 'fall', 'winter'] as const
export const TERRAINS = ['temperate', 'tropical', 'arctic', 'arid', 'coastal', 'urban'] as const
export type Season = typeof SEASONS[number]
export type Terrain = typeof TERRAINS[number]

// Audience of the scene description written after translation.
export const PURPOSES = ['general', 'defense', 'flood'] as const
export type Purpose = typeof PURPOSES[number]
export const PURPOSE_LABELS: Record<Purpose, string> = {
  general: 'General',
  defense: 'Situational awareness',
  flood: 'Flood / disaster',
}

export async function uploadScene(file: File, season: Season, terrain: Terrain,
                                  purpose: Purpose = 'general', signal?: AbortSignal): Promise<JobCreated> {
  const form = new FormData()
  form.append('file', file)
  form.append('season', season)
  form.append('terrain', terrain)
  form.append('purpose', purpose)
  const t = localStorage.getItem('clearsar.token')
  const res = await fetch(apiUrl('/api/translate'), {
    method: 'POST', body: form, signal, headers: t ? { Authorization: `Bearer ${t}` } : {},
  })
  return jsonOrThrow<JobCreated>(res)
}

export async function getJob(jobId: string): Promise<JobState> {
  return jsonOrThrow<JobState>(await fetch(apiUrl(`/api/jobs/${jobId}`)))
}

export async function getResult(jobId: string): Promise<JobResult> {
  return jsonOrThrow<JobResult>(await fetch(apiUrl(`/api/jobs/${jobId}/result`)))
}

export async function getDescription(jobId: string): Promise<SceneDescription> {
  return jsonOrThrow<SceneDescription>(await fetch(apiUrl(`/api/jobs/${jobId}/description`)))
}

export async function regenerateDescription(jobId: string, purpose: Purpose): Promise<SceneDescription> {
  const form = new FormData()
  form.append('purpose', purpose)
  const res = await fetch(apiUrl(`/api/jobs/${jobId}/description`), { method: 'POST', body: form })
  return jsonOrThrow<SceneDescription>(res)
}

export async function listScenes(): Promise<SceneSummary[]> {
  return jsonOrThrow<SceneSummary[]>(await fetch(apiUrl('/api/scenes')))
}

// ======================================================================
// Auth (FR 3.2.8) + admin API (UC-07 monitor, UC-08 evaluate, UC-09 datasets)
// ======================================================================
const TOKEN_KEY = 'clearsar.token'

export interface User { id: number; email: string; full_name: string | null; role: 'admin' | 'analyst' }

export const getToken = () => localStorage.getItem(TOKEN_KEY)
export const clearToken = () => localStorage.removeItem(TOKEN_KEY)

function authHeaders(): Record<string, string> {
  const t = getToken()
  return t ? { Authorization: `Bearer ${t}` } : {}
}

async function authFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const res = await fetch(apiUrl(path), { ...init, headers: { ...authHeaders(), ...(init.headers ?? {}) } })
  if (res.status === 401) {
    clearToken()
    window.dispatchEvent(new Event('clearsar:signed-out'))
  }
  return res
}

const json = (body: unknown): RequestInit => ({
  headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
})

export async function login(email: string, password: string): Promise<User> {
  const res = await fetch(apiUrl('/api/auth/login'), { method: 'POST', ...json({ email, password }) })
  const out = await jsonOrThrow<{ token: string; user: User }>(res)
  localStorage.setItem(TOKEN_KEY, out.token)
  return out.user
}

export async function me(): Promise<User | null> {
  if (!getToken()) return null
  const res = await authFetch('/api/auth/me')
  return res.ok ? (res.json() as Promise<User>) : null
}

// ---- UC-07 Monitor Performance
export interface AdminStats {
  jobs: { total: number; last_24h: number; queued: number; running: number; completed: number
          failed: number; success_rate: number | null; retried: number }
  processing_s: { avg: number | null; p50: number | null; p95: number | null; min: number | null; max: number | null }
  description_s: { avg: number | null; p95: number | null; engines: Record<string, number>; failed: number }
  daily: { date: string; completed: number; failed: number }[]
  recent_failures: { job_id: string; filename: string; error: string | null; created_at: string; attempts: number }[]
  system: {
    status: string; uptime_s: number; inference_mode: string; describe_mode: string
    model: string | null; method: string | null; steps: number | null; database: string
    gpu: { available: boolean; name?: string; memory_used_mb?: number; memory_total_mb?: number; note?: string }
    process_memory_mb: number | null; cpu_count: number | null; storage_mb: number
    disk_free_gb: number; disk_total_gb: number; translate_timeout_s: number; max_attempts: number
  }
  datasets: number
  evaluations: number
  generated_at: string
}

export const getStats = async () => jsonOrThrow<AdminStats>(await authFetch('/api/admin/stats'))

// ---- UC-09 Manage Dataset
export type DatasetSplit = 'train' | 'val' | 'test'
export interface Dataset {
  id: number; name: string; description: string | null; source: string; split: DatasetSplit
  status: 'processing' | 'ready' | 'invalid'; num_pairs: number; skipped: number; size_mb: number
  report: { skipped: string[]; skipped_total: number } | null; error: string | null
  created_at: string; updated_at: string; sample_pairs?: string[]
}

export const listDatasets = async () => jsonOrThrow<Dataset[]>(await authFetch('/api/admin/datasets'))
export const getDataset = async (id: number) => jsonOrThrow<Dataset>(await authFetch(`/api/admin/datasets/${id}`))

export async function uploadDataset(file: File, meta: { name: string; description: string; source: string; split: DatasetSplit },
                                    onProgress?: (pct: number) => void): Promise<Dataset> {
  // XHR so the admin sees upload progress on large archives
  const form = new FormData()
  form.append('file', file)
  Object.entries(meta).forEach(([k, v]) => form.append(k, v))
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', apiUrl('/api/admin/datasets'))
    const t = getToken()
    if (t) xhr.setRequestHeader('Authorization', `Bearer ${t}`)
    xhr.upload.onprogress = e => { if (e.lengthComputable) onProgress?.(Math.round(100 * e.loaded / e.total)) }
    xhr.onload = () => {
      let body: any = null
      try { body = JSON.parse(xhr.responseText) } catch { /* ignore */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as Dataset)
      else reject(new Error(body?.detail ?? `Upload failed (${xhr.status})`))
    }
    xhr.onerror = () => reject(new Error('Network error during upload'))
    xhr.send(form)
  })
}

export const updateDataset = async (id: number, patch: Partial<Pick<Dataset, 'name' | 'description' | 'source' | 'split'>>) =>
  jsonOrThrow<Dataset>(await authFetch(`/api/admin/datasets/${id}`, { method: 'PATCH', ...json(patch) }))

export async function deleteDataset(id: number): Promise<void> {
  const res = await authFetch(`/api/admin/datasets/${id}`, { method: 'DELETE' })
  if (!res.ok) await jsonOrThrow(res)
}

// ---- UC-08 Evaluate Model
export interface EvalRun {
  id: number; dataset_id: number | null; dataset_name: string | null; model_name: string; inference_mode: string
  status: 'queued' | 'running' | 'completed' | 'failed'; num_samples: number; done_samples: number
  psnr: number | null; ssim: number | null; psnr_std: number | null; ssim_std: number | null
  avg_inference_s: number | null; error: string | null; created_at: string; completed_at: string | null
  elapsed_s: number | null; samples?: { name: string; psnr: number; ssim: number; seconds: number }[]
}
export interface Baseline {
  id: number; name: string; kind: string; psnr: number | null; ssim: number | null
  lpips: number | null; fid: number | null; notes: string | null; source_url: string | null
}

export const listEvaluations = async () => jsonOrThrow<EvalRun[]>(await authFetch('/api/admin/evaluations'))
export const getEvaluation = async (id: number) => jsonOrThrow<EvalRun>(await authFetch(`/api/admin/evaluations/${id}`))
export const startEvaluation = async (dataset_id: number, max_samples: number) =>
  jsonOrThrow<EvalRun>(await authFetch('/api/admin/evaluations', { method: 'POST', ...json({ dataset_id, max_samples }) }))
export const listBaselines = async () => jsonOrThrow<Baseline[]>(await authFetch('/api/admin/baselines'))
export const addBaseline = async (b: Omit<Baseline, 'id'>) =>
  jsonOrThrow<Baseline>(await authFetch('/api/admin/baselines', { method: 'POST', ...json(b) }))
export async function deleteBaseline(id: number): Promise<void> {
  const res = await authFetch(`/api/admin/baselines/${id}`, { method: 'DELETE' })
  if (!res.ok) await jsonOrThrow(res)
}
