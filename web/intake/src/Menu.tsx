import type { Me } from './api.ts'
import { SITE_NAME } from './name.ts'
import { useStaff } from './session.ts'

const PAGES = { dashboard: 'Dashboard', queue: 'Queue', viewer: 'Viewer' }

type Props = {
  at: keyof typeof PAGES
  /** From the page's own data, so undefined until that has loaded. */
  me?: Me
  /** Something lies over the page. */
  covered?: boolean
  onSignOut?: () => void
}

/** The top of every page of the app. */
export function Menu({ at, me, covered, onSignOut }: Props) {
  const { signOut, welcome } = useStaff()
  return (
    <header className="menu" inert={covered}>
      <span className="wordmark">{SITE_NAME}</span>
      <nav aria-label="Pages of this site">
        {(Object.keys(PAGES) as (keyof typeof PAGES)[]).map((page) => (
          <a key={page} href={`/${page}/`} aria-current={page === at ? 'page' : undefined}>
            {PAGES[page]}
          </a>
        ))}
      </nav>
      <div className="who">
        {me && <span>{me.role === 'manager' ? `${me.name} (manager)` : me.name}</span>}
        <button type="button" className="plain" onClick={() => (onSignOut ?? signOut)()}>
          Sign out
        </button>
      </div>
      {welcome && (
        <p className="note" role="status">
          {welcome}
        </p>
      )}
    </header>
  )
}
