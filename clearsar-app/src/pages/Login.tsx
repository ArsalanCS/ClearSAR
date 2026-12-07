import { useState } from 'react'
import { login, User } from '../api'

interface Props {
  onSignedIn: (u: User) => void
  reason?: string | null
}

// FR 3.2.8 — admin login. Monitoring, datasets and model evaluation are admin-only.
export default function Login({ onSignedIn, reason }: Props) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      onSignedIn(await login(email, password))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sign in failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="page on" id="p-login">
      <div className="auth-wrap">
        <form className="auth-card" onSubmit={submit}>
          <img src="/logo.png" alt="ClearSAR" className="auth-logo" />
          <h2>Admin sign in</h2>
          <p className="muted">{reason ?? 'Sign in to monitor the system, manage datasets and evaluate the model.'}</p>

          <label className="field">
            <span>Email</span>
            <input type="email" autoComplete="username" required value={email}
                   onChange={e => setEmail(e.target.value)} placeholder="admin@clearsar.com" />
          </label>
          <label className="field">
            <span>Password</span>
            <input type="password" autoComplete="current-password" required value={password}
                   onChange={e => setPassword(e.target.value)} />
          </label>

          {error && <div className="alert danger">{error}</div>}

          <button className="btn primary block" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
        </form>
      </div>
    </section>
  )
}
