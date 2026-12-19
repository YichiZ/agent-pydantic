import { useEffect, useState } from 'react'
import type { Session, SupabaseClient } from '@supabase/supabase-js'
import { Brand } from '@/components/brand'
import { ChatList } from '@/components/ChatList'
import { ChatPane } from '@/components/ChatPane'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { listProjects, type Project } from '@/lib/chats'
import { navigate, PATHS } from '@/lib/route'

const PROJECT_KEY = 'tutor.projectId'

function savedProjectId(): string | null {
  try { return localStorage.getItem(PROJECT_KEY) } catch { return null }
}

function saveProjectId(id: string) {
  try { localStorage.setItem(PROJECT_KEY, id) } catch { /* storage blocked: the choice just isn't remembered */ }
}

/** The signed-in app: project picker, chat list, chat pane. */
export function Dashboard({ sb, session }: { sb: SupabaseClient; session: Session }) {
  const [projects, setProjects] = useState<Project[] | null>(null)  // null until loaded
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

  async function logOut() {
    const { error } = await sb.auth.signOut()
    if (error) return setError(error.message)
    // An explicit log out lands on the home page (a signed-out /app would otherwise go to /login).
    navigate(PATHS.home)
  }

  const email = session.user.email ?? ''
  return (
    <div className="flex h-svh flex-col bg-white">
      <header className="flex items-center gap-3 border-b bg-paper px-4 py-2.5">
        <Brand className="mr-1" />
        {projects && projects.length > 0 && projectId && (
          <Select value={projectId} onValueChange={chooseProject}>
            <SelectTrigger aria-label="Project" className="w-36 sm:w-64"><SelectValue /></SelectTrigger>
            <SelectContent>
              {projects.map((p) => <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>)}
            </SelectContent>
          </Select>
        )}
        <div className="ml-auto flex items-center gap-3">
          <span className="hidden text-sm text-graphite md:inline">{email}</span>
          <span aria-hidden="true"
            className="hidden size-8 items-center justify-center rounded-full bg-pine text-sm font-medium text-paper sm:flex">
            {email.charAt(0).toUpperCase() || '?'}
          </span>
          <Button variant="outline" onClick={logOut}>Log out</Button>
        </div>
      </header>
      <main className="flex min-h-0 flex-1 flex-col">
        <h1 className="sr-only">Tutor</h1>
        {error && <p role="alert" className="p-4 text-sm text-destructive">{error}</p>}
        {!error && projects === null && <p className="p-4 text-sm text-graphite">Loading…</p>}
        {!error && projects?.length === 0 && (
          <div className="flex flex-1 flex-col items-center justify-center gap-2 p-6 text-center">
            <h2 className="font-serif text-[2rem] font-medium leading-tight text-ink">No projects yet</h2>
            <p className="max-w-sm text-sm text-graphite">The site owner adds projects. When there is one, it appears here.</p>
          </div>
        )}
        {!error && projectId && (
          <div className="flex min-h-0 flex-1">
            <aside className="w-72 shrink-0 overflow-y-auto border-r bg-paper p-3">
              <ChatList key={projectId} sb={sb} projectId={projectId} selectedId={chatId} onSelect={setChatId} refreshKey={listKey} />
            </aside>
            <div className="flex min-w-0 flex-1 flex-col">
              <ChatPane key={projectId} sb={sb} projectId={projectId} userId={session.user.id} chatId={chatId}
                onChatCreated={setChatId} onTurnDone={() => setListKey((k) => k + 1)} />
            </div>
          </div>
        )}
      </main>
    </div>
  )
}
