import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { Session, SupabaseClient } from '@supabase/supabase-js'
import { Alert, Card, Checking, LinkBroken, LinkQuestion, NewPassword, SignedOut } from './Account.tsx'
import { NO_API } from './api.ts'
import { takeLink, type Link } from './link.ts'
import { SITE_NAME } from './name.ts'
import { SessionContext } from './session.ts'
import { SESSION_KEY } from './site.ts'
import { ENDED, isUnreachable, staffApi, type Handlers } from './staffApi.ts'

// The user whose reset link was opened in this tab. The link is gone after the first load, so a reload needs this.
const RECOVERY_KEY = 'intake-queue.recovering'

function savedRecovering(): string | null {
  try {
    return sessionStorage.getItem(RECOVERY_KEY)
  } catch {
    return null
  }
}

function saveRecovering(userId: string | null) {
  try {
    if (userId) sessionStorage.setItem(RECOVERY_KEY, userId)
    else sessionStorage.removeItem(RECOVERY_KEY)
  } catch {
    // Storage is blocked: a reload before the new password is saved opens the page.
  }
}

function forgetSession() {
  try {
    localStorage.removeItem(SESSION_KEY)
  } catch {
    // Storage is blocked, so nothing was saved.
  }
}

const LONGEST_CHECK_MS = 10_000
const UNCHECKED = "Your sign-in is saved, but it can't be checked right now. Check your connection, then try again."

/** A link, whose account it opens once Supabase has said so, and whether the reader agreed to that. */
type OpenedLink = Link & { email?: string; accepted?: boolean }

type Props = { sb: SupabaseClient; link: Link | null; children: ReactNode; onReconnect: () => void }
export type SignedInProps = Pick<Props, 'link' | 'children'> & { sb: SupabaseClient | null; reconnect?: () => SupabaseClient | null }

/** Shows the page only to someone who is signed in. Everyone else gets a form, at the address they asked for. */
export function SignedIn({ sb: first, reconnect, ...rest }: SignedInProps) {
  const [sb, setSb] = useState(first)
  if (sb) return <Gate sb={sb} onReconnect={() => reconnect && setSb(reconnect())} {...rest} />
  return (
    <Card title={SITE_NAME}>
      <p>This site isn't set up.</p>
    </Card>
  )
}

/** Decides what a visitor sees: a form, a refusal, or the page. */
function Gate({ sb, link: firstLink, children, onReconnect }: Props) {
  const [session, setSession] = useState<Session | null | undefined>(undefined) // undefined until Supabase has answered
  const [unchecked, setUnchecked] = useState(false) // a session is saved, but Supabase can't be asked about it
  const [link, setLink] = useState<OpenedLink | null>(firstLink)
  const [unreachable, setUnreachable] = useState(false)
  const [recovering, setRecovering] = useState(savedRecovering)
  const [denied, setDenied] = useState<{ userId: string; message: string } | null>(null)
  const [why, setWhy] = useState('')
  const [welcome, setWelcome] = useState('')
  const current = useRef<Session | null>(undefined) // undefined until Supabase has answered
  const lastUser = useRef<string>(undefined)

  const markRecovering = useCallback((userId: string | null) => {
    saveRecovering(userId)
    setRecovering(userId)
  }, [])

  const adopt = useCallback((next: Session | null) => {
    const user = next?.user.id
    if (user && lastUser.current !== user) {
      // The selected referral was the previous user's choice.
      if (lastUser.current) history.replaceState(history.state, '', location.pathname)
      lastUser.current = user
      setDenied(null)
      setWelcome('')
    }
    if (next) setWhy('')
    current.current = next
    setSession(next)
  }, [])

  useEffect(() => {
    const { data } = sb.auth.onAuthStateChange((event, next) => {
      if (event === 'SIGNED_OUT') {
        markRecovering(null)
        if (current.current !== null) setWhy(ENDED) // not by a sign-out here, which comes first
      }
      if (event !== 'INITIAL_SESSION' || next) return adopt(next)
      // No session, or one that couldn't be refreshed: only getSession tells which.
      void sb.auth.getSession().then(({ data: { session: saved }, error }) => {
        if (current.current) return // signed in meanwhile
        if (!saved && isUnreachable(error)) setUnchecked(true)
        else adopt(saved)
      })
    })
    return () => data.subscription.unsubscribe()
  }, [sb, adopt, markRecovering])

  useEffect(() => {
    if (session !== undefined || unchecked) return
    const timer = setTimeout(() => setUnchecked(true), LONGEST_CHECK_MS)
    return () => clearTimeout(timer)
  }, [session, unchecked])

  // Going back can bring up the page as it was before signing out on another one.
  useEffect(() => {
    const onPageShow = ({ persisted }: PageTransitionEvent) => {
      if (!persisted) return
      void sb.auth.getSession().then(({ data, error }) => {
        if (data.session || !isUnreachable(error)) adopt(data.session)
      })
    }
    window.addEventListener('pageshow', onPageShow)
    return () => window.removeEventListener('pageshow', onPageShow)
  }, [sb, adopt])

  // A link pasted into this tab changes only the hash, so the page doesn't load again.
  useEffect(() => {
    const onHashChange = () => {
      const next = takeLink()
      if (!next) return
      setUnreachable(false)
      setLink(next)
    }
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])

  useEffect(() => {
    if (link?.kind !== 'tokens' || unreachable) return
    if (link.email && !link.accepted) return // the reader is being asked
    let gone = false
    const { access_token, refresh_token } = link
    const failed = (error: unknown) => (isUnreachable(error) ? setUnreachable(true) : setLink({ kind: 'broken' }))
    const ask = async () => {
      const { data, error } = await sb.auth
        .getUser(access_token)
        .catch((thrown: unknown) => ({ data: { user: null }, error: thrown }))
      if (gone) return
      if (!data.user) return failed(error)
      setLink({ ...link, email: data.user.email || data.user.id })
    }
    const open = async () => {
      const { data, error } = await sb.auth
        .setSession({ access_token, refresh_token })
        .catch((thrown: unknown) => ({ data: { session: null }, error: thrown }))
      if (gone) return
      if (!data.session) return failed(error)
      markRecovering(data.session.user.id)
      adopt(data.session)
      setLink(null)
    }
    void (link.accepted ? open() : ask())
    return () => {
      gone = true
    }
  }, [sb, link, unreachable, adopt, markRecovering])

  // Shows the form at once. supabase-js would first wait for a refresh under way, and a tab closed meanwhile would leave
  // the session for whoever opens the browser next, so it is removed here; the refresh then discards what it gets.
  const signOut = useCallback(
    (reason = '') => {
      const token = current.current?.access_token
      forgetSession()
      markRecovering(null)
      setWelcome('')
      setLink(null)
      setDenied(null)
      adopt(null)
      setWhy(reason)
      const warn = (error: unknown) => console.warn('Supabase did not confirm the sign-out.', error)
      sb.auth.signOut({ scope: 'local' }).then(({ error }) => error && warn(error), warn) // tells the other tabs
      // With the session gone from here, only this ends it at Supabase.
      if (token) sb.auth.admin.signOut(token, 'local').then(({ error }) => error && warn(error), warn)
    },
    [sb, adopt, markRecovering],
  )

  // An answer to an older token says nothing about the session on screen.
  const onEnded = useCallback(
    (token: string | null) => {
      if (current.current && (token === null || token === current.current.access_token)) {
        signOut(ENDED)
      }
    },
    [signOut],
  )
  const onDenied = useCallback((token: string, message: string) => {
    if (current.current?.access_token === token) setDenied({ userId: current.current.user.id, message })
  }, [])

  if (link?.kind === 'tokens') {
    if (link.email && !link.accepted) {
      return <LinkQuestion email={link.email} onContinue={() => setLink({ ...link, accepted: true })} onCancel={() => setLink(null)} />
    }
    return <Checking what="link" problem={unreachable && NO_API} onRetry={() => setUnreachable(false)} />
  }
  if (session === undefined) {
    const onRetry = () => {
      setUnchecked(false)
      onReconnect()
    }
    return <Checking what="sign-in" problem={unchecked && UNCHECKED} onRetry={onRetry} />
  }
  if (!session) return <SignedOut sb={sb} why={why} brokenLink={link !== null} onLinkSeen={() => setLink(null)} />
  const { id, email = '' } = session.user
  if (link) return <LinkBroken onContinue={() => setLink(null)} />
  if (recovering === id) {
    const onDone = (message: string) => {
      setWelcome(message)
      markRecovering(null)
    }
    return <NewPassword key={id} sb={sb} email={email} onDone={onDone} onSignOut={() => signOut()} />
  }
  if (denied?.userId === id) {
    return (
      <Card title={SITE_NAME}>
        <Alert>{denied.message}</Alert>
        <p className="meta">You are signed in as {email}.</p>
        <button type="button" className="primary" onClick={() => signOut()}>
          Sign out
        </button>
      </Card>
    )
  }
  // Keyed by user, so that nothing of one user is left for the next.
  return (
    <Provider key={id} sb={sb} userId={id} welcome={welcome} onEnded={onEnded} onDenied={onDenied} onSession={adopt} onSignOut={signOut}>
      {children}
    </Provider>
  )
}

type ProviderProps = Handlers & Pick<Props, 'sb' | 'children'> & { userId: string; welcome: string; onSignOut: () => void }

function Provider({ sb, userId, welcome, onEnded, onDenied, onSession, onSignOut, children }: ProviderProps) {
  const api = useMemo(
    () => staffApi(sb, userId, { onEnded, onDenied, onSession }),
    [sb, userId, onEnded, onDenied, onSession],
  )
  const session = useMemo(() => ({ userId, api, welcome, signOut: () => onSignOut() }), [userId, api, welcome, onSignOut])
  return (
    <SessionContext value={session}>
      <div className="site">{children}</div>
    </SessionContext>
  )
}
