import { useEffect, useState } from 'react'
import type { Session, SupabaseClient } from '@supabase/supabase-js'
import { ChatList } from '@/components/ChatList'
import { ChatPane } from '@/components/ChatPane'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { listProjects, type Project } from '@/lib/chats'
import { supabase } from '@/lib/supabase'
import { UpdatePasswordForm } from '@/components/update-password-form'
import { Auth } from '@/pages/Auth'

const PROJECT_KEY = 'tutor.projectId'

function savedProjectId(): string | null {
  try { return localStorage.getItem(PROJECT_KEY) } catch { return null }
}

function saveProjectId(id: string) {
  try { localStorage.setItem(PROJECT_KEY, id) } catch { /* storage blocked: the choice just isn't remembered */ }
}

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

  if (session === undefined) return null
  if (!session) return <Auth sb={sb} />
  if (recovering) return <UpdatePasswordForm sb={sb} onDone={() => markRecovering(false)} />
  // Keyed by user: another account signing in (say from a second tab) must not inherit this one's state.
  return <Home key={session.user.id} sb={sb} session={session} />
}

function Home({ sb, session }: { sb: SupabaseClient; session: Session }) {
  const [projects, setProjects] = useState<Project[]>([])
  const [projectId, setProjectId] = useState<string | null>(null)
  const [chatId, setChatId] = useState<string | null>(null)
  const [listKey, setListKey] = useState(0)
  const [error, setError] = useState('')

  useEffect(() => {
    listProjects(sb)
      .then((rows) => {
        setProjects(rows)
        const saved = savedProjectId()
        setProjectId(rows.some((p) => p.id === saved) ? saved : (rows[0]?.id ?? null))
      })
      .catch((e: Error) => setError(e.message))
  }, [sb])

  function chooseProject(id: string) {
    saveProjectId(id)
    setProjectId(id)
    setChatId(null)
  }

  return (
    <div className="flex h-svh flex-col">
      <header className="flex items-center gap-3 border-b px-4 py-2">
        <h1 className="mr-auto font-semibold">Tutor</h1>
        {projects.length > 0 && projectId && (
          <Select value={projectId} onValueChange={chooseProject}>
            <SelectTrigger aria-label="Project" className="w-64"><SelectValue /></SelectTrigger>
            <SelectContent>
              {projects.map((p) => <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>)}
            </SelectContent>
          </Select>
        )}
        <span className="text-sm text-muted-foreground">{session.user.email}</span>
        <Button variant="outline" onClick={() => sb.auth.signOut()}>Sign out</Button>
      </header>
      {error && <p role="alert" className="p-4 text-sm text-destructive">{error}</p>}
      {!error && projects.length > 0 && !projectId && <p className="p-4">Loading…</p>}
      {!error && projectId && (
        <div className="flex min-h-0 flex-1">
          <aside className="w-72 shrink-0 overflow-y-auto border-r p-3">
            <ChatList key={projectId} sb={sb} projectId={projectId} selectedId={chatId} onSelect={setChatId} refreshKey={listKey} />
          </aside>
          <main className="flex min-w-0 flex-1 flex-col">
            <ChatPane key={projectId} sb={sb} projectId={projectId} userId={session.user.id} chatId={chatId}
              onChatCreated={setChatId} onTurnDone={() => setListKey((k) => k + 1)} />
          </main>
        </div>
      )}
    </div>
  )
}
