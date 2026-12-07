import { useState, useEffect, useCallback } from 'react'
import { PageId, ADMIN_PAGES } from './types'
import { User, me, clearToken } from './api'
import ScanLine from './components/layout/ScanLine'
import Sidebar from './components/layout/Sidebar'
import TopBar from './components/layout/TopBar'
import Landing from './pages/Landing'
import Upload from './pages/Upload'
import Processing from './pages/Processing'
import Results from './pages/Results'
import Library from './pages/Library'
import Evaluation from './pages/Evaluation'
import Docs from './pages/Docs'
import Login from './pages/Login'
import Monitor from './pages/Monitor'
import Datasets from './pages/Datasets'

const KEY_MAP: Record<string, PageId> = {
  g: 'landing',
  n: 'upload',
  r: 'processing',
  v: 'results',
  l: 'dashboard',
  e: 'admin',
  d: 'docs',
}

export default function App() {
  const [page, setPage] = useState<PageId>(() => (window.location.hash.slice(1) as PageId) || 'landing')
  const [toast, setToast] = useState(false)
  const [jobId, setJobId] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [user, setUser] = useState<User | null>(null)
  const [authChecked, setAuthChecked] = useState(false)
  const [afterLogin, setAfterLogin] = useState<PageId | null>(null)

  const navigate = useCallback((to: PageId) => {
    setPage(to)
    window.history.replaceState(null, '', to === 'landing' ? window.location.pathname : `#${to}`)
    window.scrollTo({ top: 0, behavior: 'instant' })
  }, [])

  // Restore the session (FR 3.2.8)
  useEffect(() => {
    me().then(setUser).catch(() => setUser(null)).finally(() => setAuthChecked(true))
    const out = () => setUser(null)
    window.addEventListener('clearsar:signed-out', out)
    return () => window.removeEventListener('clearsar:signed-out', out)
  }, [])

  const isAdmin = user?.role === 'admin'
  // Admin-only pages need a signed-in admin
  const needsLogin = authChecked && ADMIN_PAGES.includes(page) && !isAdmin
  useEffect(() => {
    if (needsLogin) { setAfterLogin(page); setPage('login') }
  }, [needsLogin, page])

  const signOut = useCallback(() => {
    clearToken()
    setUser(null)
    if (ADMIN_PAGES.includes(page)) navigate('dashboard')
  }, [page, navigate])

  const showToast = useCallback(() => {
    setToast(true)
    setTimeout(() => setToast(false), 2000)
  }, [])

  // Keyboard shortcuts
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement
          || e.target instanceof HTMLSelectElement) return
      if (e.metaKey || e.ctrlKey || e.altKey) return
      const dest = KEY_MAP[e.key]
      if (dest) navigate(dest)
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [navigate])

  const isLanding = page === 'landing'

  return (
    <>
      <ScanLine />

      <div className="app-shell">
        <div className={`shell${isLanding ? ' landing-mode' : ''}`}>
          <Sidebar current={page} onNavigate={navigate} user={user} onSignOut={signOut} />

          <main className="main-content">
            {!isLanding && (
              <TopBar
                page={page}
                query={query}
                onQuery={q => {
                  setQuery(q)
                  // search filters the library and reports; jump to the library from elsewhere
                  if (q && page !== 'dashboard' && page !== 'docs') navigate('dashboard')
                }}
              />
            )}

            {page === 'landing'    && <Landing    onNavigate={navigate} />}
            {page === 'upload'     && <Upload     onNavigate={navigate} onJobCreated={setJobId} />}
            {page === 'processing' && <Processing onNavigate={navigate} onComplete={showToast} jobId={jobId} />}
            {page === 'results'    && <Results    onNavigate={navigate} jobId={jobId} />}
            {page === 'dashboard'  && <Library    onNavigate={navigate} onOpenScene={setJobId} query={query} />}
            {page === 'admin'      && <Evaluation onNavigate={navigate} isAdmin={isAdmin} />}
            {page === 'docs'       && <Docs       onNavigate={navigate} onOpenScene={setJobId} query={query} />}
            {page === 'login'      && (
              <Login
                reason={afterLogin ? 'This page is for administrators. Sign in to continue.' : null}
                onSignedIn={u => { setUser(u); navigate(afterLogin ?? 'monitor'); setAfterLogin(null) }}
              />
            )}
            {page === 'monitor'    && isAdmin && <Monitor />}
            {page === 'datasets'   && isAdmin && <Datasets />}
          </main>
        </div>
      </div>

      {/* Toast notification */}
      <div className={`toast${toast ? ' on' : ''}`} aria-live="polite">
        ◉ translation completed{jobId && ` · scene #${jobId.slice(0, 4).toUpperCase()}`}
      </div>
    </>
  )
}
