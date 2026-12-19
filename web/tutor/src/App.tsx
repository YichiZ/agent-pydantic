import { useEffect, useState } from 'react'
import type { Session, SupabaseClient } from '@supabase/supabase-js'
import { AuthShell } from '@/components/auth-shell'
import { UpdatePasswordForm } from '@/components/update-password-form'
import { navigate, PATHS, usePath } from '@/lib/route'
import { supabase } from '@/lib/supabase'
import { Auth } from '@/pages/Auth'
import { Dashboard } from '@/pages/Dashboard'
import { Landing } from '@/pages/Landing'

const KNOWN_PATHS: readonly string[] = Object.values(PATHS)

// supabase-js turns the reset link into a session, emits PASSWORD_RECOVERY once and strips the link from the URL
// (implicit `#...&type=recovery` and PKCE `?code=` alike), so a reload can't see it: this tab remembers it instead.
const RECOVERY_KEY = 'tutor.recovering'

function savedRecovering(): boolean {
  try { return sessionStorage.getItem(RECOVERY_KEY) === '1' } catch { return false }
}

function saveRecovering(on: boolean) {
  try {
    if (on) sessionStorage.setItem(RECOVERY_KEY, '1')
    else sessionStorage.removeItem(RECOVERY_KEY)
  } catch { /* storage blocked: a reload mid-recovery lands in the app */ }
}

export default function App() {
  if (!supabase) {
    return <p className="p-4">Missing VITE_SUPABASE_URL or VITE_SUPABASE_ANON_KEY; copy .env.example to .env.local.</p>
  }
  return <Authed sb={supabase} />
}

function Authed({ sb }: { sb: SupabaseClient }) {
  const [session, setSession] = useState<Session | null | undefined>(undefined)
  // Set when the user lands from a reset email: they choose a new password before the app.
  const [recovering, setRecovering] = useState(savedRecovering)
  const markRecovering = (on: boolean) => { saveRecovering(on); setRecovering(on) }

  useEffect(() => {
    sb.auth.getSession().then(({ data }) => setSession(data.session))
    const { data } = sb.auth.onAuthStateChange((event, s) => {
      if (event === 'PASSWORD_RECOVERY') markRecovering(true)
      if (event === 'SIGNED_OUT') markRecovering(false)
      setSession(s)
    })
    return () => data.subscription.unsubscribe()
  }, [sb])

  const path = usePath()
  // Where this path should go instead, if anywhere. Recovery outranks every route while it lasts.
  let redirect: string | null = null
  if (session !== undefined && !(session && recovering)) {
    if (!KNOWN_PATHS.includes(path)) redirect = PATHS.home
    else if (session && path !== PATHS.app) redirect = PATHS.app
    else if (!session && path === PATHS.app) redirect = PATHS.login
  }
  useEffect(() => { if (redirect) navigate(redirect, { replace: true }) }, [redirect])

  if (session === undefined || redirect) return null
  if (session && recovering) {
    return <AuthShell><UpdatePasswordForm sb={sb} onDone={() => markRecovering(false)} /></AuthShell>
  }
  if (path === PATHS.home) return <Landing />
  // Keyed by user: another account signing in (say from a second tab) must not inherit this one's state.
  if (session) return <Dashboard key={session.user.id} sb={sb} session={session} />
  return <Auth sb={sb} />
}
