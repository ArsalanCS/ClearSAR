import { PageId } from '../../types'
import { User } from '../../api'

interface Props {
  current: PageId
  onNavigate: (page: PageId) => void
  user: User | null
  onSignOut: () => void
}

const NAV_ITEMS = [
  {
    section: 'Workspace',
    items: [
      { id: 'landing' as PageId, label: 'Overview', icon: (<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"><path d="M3 12l9-9 9 9M5 10v10h14V10"/></svg>) },
      { id: 'upload' as PageId, label: 'New translation', icon: (<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"><path d="M12 4v12m0 0l-4-4m4 4l4-4M5 20h14"/></svg>) },
      { id: 'processing' as PageId, label: 'Active runs', icon: (<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>) },
      { id: 'results' as PageId, label: 'Scene viewer', icon: (<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"><rect x="3" y="4" width="18" height="16" rx="1"/><line x1="12" y1="4" x2="12" y2="20"/></svg>) },
      { id: 'dashboard' as PageId, label: 'Library', icon: (<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/></svg>) },
    ],
  },
  {
    section: 'Research',
    items: [
      { id: 'admin' as PageId, label: 'Evaluation', shortcut: 'E', icon: (<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"><path d="M3 17l5-5 4 4 4-6 5 7"/><path d="M3 20h18"/></svg>) },
      { id: 'docs' as PageId, label: 'Docs & reports', shortcut: 'D', icon: (<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"><path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 13h7M9 17h5"/></svg>) },
    ],
  },
  {
    section: 'Admin',
    items: [
      { id: 'monitor' as PageId, label: 'System monitor', icon: (<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"><rect x="3" y="4" width="18" height="12" rx="1"/><path d="M8 20h8M12 16v4M6 12l3-3 3 2 4-4"/></svg>) },
      { id: 'datasets' as PageId, label: 'Datasets', icon: (<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6"><ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/></svg>) },
    ],
  },
]

export default function Sidebar({ current, onNavigate, user, onSignOut }: Props) {
  return (
    <aside className="sidebar">
      <div className="brand"><img src="/logo.png" alt="ClearSAR — Radar to Reality" className="brand-logo" /></div>

      <nav>
        {NAV_ITEMS.map(group => (
          <div key={group.section}>
            <div className="side-sect">{group.section}</div>
            {group.items.map(item => (
              <div
                key={item.id}
                className={`nv${current === item.id ? ' on' : ''}`}
                onClick={() => onNavigate(item.id)}
              >
                {item.icon}
                {item.label}
                {group.section === 'Admin' && !user && <svg className="lock" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-label="Admin only"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>}
              </div>
            ))}
          </div>
        ))}
      </nav>

      <div className="side-user">
        {user ? (
          <>
            <div className="avatar">{(user.full_name || user.email).slice(0, 1).toUpperCase()}</div>
            <div className="who">
              <b>{user.full_name || user.email}</b>
              <span>{user.role}</span>
            </div>
            <button className="btn small" onClick={onSignOut}>Sign out</button>
          </>
        ) : (
          <button className="btn block" onClick={() => onNavigate('login')}>Admin sign in</button>
        )}
      </div>
    </aside>
  )
}
