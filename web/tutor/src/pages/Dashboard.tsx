import { useEffect, useState } from 'react'
import type { Session, SupabaseClient } from '@supabase/supabase-js'
import { PanelLeft } from 'lucide-react'
import { authLinkClass } from '@/components/auth-shell'
import { Brand } from '@/components/brand'
import { ChatList } from '@/components/ChatList'
import { ChatPane } from '@/components/ChatPane'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { ensureStarterProjects, listProjects, type Project } from '@/lib/chats'
import { navigate, PATHS } from '@/lib/route'
import { cn } from '@/lib/utils'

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
  const [drawer, setDrawer] = useState(false)  // the chat list on phones

  // The drawer is phones-only: widening past md would leave its overlay and focus trap over the desktop layout.
  useEffect(() => {
    const wide = window.matchMedia?.('(min-width: 768px)')
    const close = () => { if (wide?.matches) setDrawer(false) }
    wide?.addEventListener('change', close)
    return () => wide?.removeEventListener('change', close)
  }, [])

  useEffect(() => {
    // Seed first so a new user's starter project is in the list; a failed seed never blocks the app.
    ensureStarterProjects(sb)
      .catch((e: Error) => console.warn(`ensure_starter_projects failed: ${e.message}`))
      .then(() => listProjects(sb))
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

  // Picking or starting a chat closes the phone drawer; Radix returns focus to the toggle.
  function selectChat(id: string | null) {
    setChatId(id)
    setDrawer(false)
  }

  const email = session.user.email ?? ''
  const project = projects?.find((p) => p.id === projectId)
  const chatList = projectId && (
    <ChatList key={projectId} sb={sb} projectId={projectId} selectedId={chatId} onSelect={selectChat} refreshKey={listKey} />
  )
  return (
    <div className="flex h-dvh flex-col bg-white">
      <header className="flex items-center gap-2 border-b bg-paper px-3 py-2.5 sm:gap-3 sm:px-4">
        {projectId && (
          <Dialog open={drawer} onOpenChange={setDrawer}>
            <DialogTrigger asChild>
              <Button variant="ghost" size="icon" aria-label="Chats" aria-expanded={drawer} className="-ml-2 md:hidden">
                <PanelLeft />
              </Button>
            </DialogTrigger>
            <DialogContent showCloseButton={false} aria-describedby={undefined}
              className={cn('top-0 left-0 h-dvh w-80 max-w-[85vw] translate-x-0 translate-y-0 grid-cols-[minmax(0,1fr)] content-start overflow-y-auto',
                'rounded-none bg-paper p-3 ring-0 shadow-xl sm:max-w-[85vw] md:hidden',
                'duration-200 data-open:zoom-in-100 data-open:slide-in-from-left data-closed:zoom-out-100',
                'data-closed:slide-out-to-left')}>
              <DialogTitle className="sr-only">Chats</DialogTitle>
              {chatList}
            </DialogContent>
          </Dialog>
        )}
        <Brand className="mr-1 shrink-0 [&>span]:max-sm:sr-only" />
        {projects && projects.length > 0 && projectId && (
          <Select value={projectId} onValueChange={chooseProject}>
            <SelectTrigger aria-label="Project" className="min-w-0 flex-1 sm:w-64 sm:flex-none"><SelectValue /></SelectTrigger>
            <SelectContent>
              {projects.map((p) => <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>)}
            </SelectContent>
          </Select>
        )}
        <div className="ml-auto flex shrink-0 items-center gap-3">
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
            <p className="max-w-sm text-sm text-graphite">Starter content is temporarily unavailable. Try again later.</p>
            <SupportLink subject="Tutor: starter content unavailable" email={email} />
          </div>
        )}
        {!error && projectId && (
          <div className="flex min-h-0 flex-1">
            <aside className="hidden w-72 shrink-0 overflow-y-auto border-r bg-paper p-3 md:block">{chatList}</aside>
            <div className="flex min-w-0 flex-1 flex-col">
              <ChatPane key={projectId} sb={sb} projectId={projectId} userId={session.user.id} chatId={chatId}
                projectName={project?.name} onChatCreated={setChatId} onTurnDone={() => setListKey((k) => k + 1)} />
            </div>
          </div>
        )}
      </main>
    </div>
  )
}

/** Contact the founder by email (design doc §3.5); hidden when VITE_SUPPORT_EMAIL is unset. */
function SupportLink({ subject, email }: { subject: string; email: string }) {
  const to = import.meta.env.VITE_SUPPORT_EMAIL as string | undefined
  if (!to) return null
  const query = new URLSearchParams({ subject, body: `My account: ${email}` }).toString().replaceAll('+', '%20')
  return <a href={`mailto:${to}?${query}`} className={cn(authLinkClass, 'text-sm')}>Contact the founder</a>
}
