import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import type { Session, SupabaseClient } from '@supabase/supabase-js'
import { Menu, MessageCircle, PanelRight, SquarePen } from 'lucide-react'
import { ChatPane } from '@/components/ChatPane'
import { SupportLink } from '@/components/SupportLink'
import { Button } from '@/components/ui/button'
import { ChatColumn, ChatPill, useDockPrefs } from '@/components/shell/DockedChat'
import { Drawer } from '@/components/shell/Drawer'
import { LimitsNotice } from '@/components/shell/LimitsNotice'
import { ProjectSwitcher } from '@/components/shell/ProjectSwitcher'
import { Sidebar } from '@/components/shell/Sidebar'
import { useChatState } from '@/lib/chat-state'
import { ensureStarterProjects, listProjects, type Project } from '@/lib/chats'
import type { Usage } from '@/lib/limits'
import { PREFS, readPref, writePref } from '@/lib/prefs'
import { myUsage } from '@/lib/projects'
import { chatPath, matchApp, navigate, PATHS, usePath, type AppRoute } from '@/lib/route'
import { cn } from '@/lib/utils'
import { Threads, ThreadsDrawer } from '@/pages/Chats'
import { KnowledgeBase } from '@/pages/KnowledgeBase'
import { Learn } from '@/pages/Learn'
import { Plan } from '@/pages/Plan'
import { Profile } from '@/pages/Profile'
import { Settings } from '@/pages/Settings'
import { FOCUS } from '@/pages/landing/styles'

const CHATS: AppRoute = { page: 'chats', chatId: null }

/** A media query as state; false where matchMedia is missing (jsdom). */
function useMedia(query: string): boolean {
  return useSyncExternalStore((cb) => {
    const m = window.matchMedia?.(query)
    m?.addEventListener('change', cb)
    return () => m?.removeEventListener('change', cb)
  }, () => window.matchMedia?.(query).matches ?? false)
}

/** The signed-in app (design doc §3.2): seeds and loads the user's projects and usage, then the project's workspace. */
export function Shell({ sb, session }: { sb: SupabaseClient; session: Session }) {
  const [projects, setProjects] = useState<Project[] | null>(null)  // null until loaded
  const [projectId, setProjectId] = useState<string | null>(null)
  const [usage, setUsage] = useState<Usage | null>(null)
  const [usageError, setUsageError] = useState('')
  const [error, setError] = useState('')
  const [signOutError, setSignOutError] = useState('')
  const email = session.user.email ?? ''

  const refreshUsage = useCallback(() => myUsage(sb)
    .then((u) => { setUsage(u); setUsageError('') })
    .catch((e: Error) => { console.warn(`my_usage failed: ${e.message}`); setUsageError(e.message) }), [sb])

  /** Re-reads the projects and opens `prefer`, else the remembered one, else the first. */
  const loadProjects = useCallback(async (prefer?: string | null) => {
    const rows = await listProjects(sb)
    setProjects(rows)
    const saved = readPref(PREFS.projectId)
    const pick = [prefer, saved].find((id) => rows.some((p) => p.id === id)) ?? rows[0]?.id ?? null
    setProjectId(pick)
    if (pick) writePref(PREFS.projectId, pick)
    return pick
  }, [sb])

  useEffect(() => {
    // Seed first so a new user's starter project is in the list; a failed seed never blocks the app.
    ensureStarterProjects(sb)
      .catch((e: Error) => console.warn(`ensure_starter_projects failed: ${e.message}`))
      .then(() => loadProjects())
      .catch((e: Error) => setError(e.message))
    void refreshUsage()
  }, [sb, loadProjects, refreshUsage])

  /** A chat URL belongs to one project: leave it when the project changes. */
  function leaveChat() {
    if (matchApp(window.location.pathname)?.chatId) navigate(chatPath(null), { replace: true })
  }

  function chooseProject(id: string) {
    writePref(PREFS.projectId, id)
    setProjectId(id)
    leaveChat()
  }

  async function projectsChanged(select?: string) {
    try {
      if (await loadProjects(select) !== projectId) leaveChat()
    } catch (e) {
      setError((e as Error).message)
    }
    void refreshUsage()
  }

  async function signOut() {
    const { error } = await sb.auth.signOut()
    if (error) return setSignOutError(error.message)
    navigate(PATHS.home)  // an explicit sign-out lands on the home page, not /login
  }

  const project = projects?.find((p) => p.id === projectId)
  if (!project) {
    return (
      <main className="flex h-dvh flex-col items-center justify-center gap-2 bg-paper p-6 text-center">
        <h1 className="sr-only">Tutor</h1>
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        {!error && projects === null && <p className="text-sm text-graphite">Loading…</p>}
        {!error && projects?.length === 0 && <>
          <h2 className="font-serif text-[2rem] leading-tight font-medium text-ink">No projects yet</h2>
          <p className="max-w-sm text-sm text-graphite">Starter content is temporarily unavailable. Try again later.</p>
          <SupportLink subject="Tutor: starter content unavailable" email={email} />
          <p className="mt-6 text-sm text-graphite">Signed in as <span className="text-ink">{email}</span></p>
          <Button variant="outline" className="mt-2" onClick={signOut}>Sign out</Button>
          {signOutError && <p role="alert" className="text-sm text-destructive">{signOutError}</p>}
        </>}
      </main>
    )
  }
  return (
    <Workspace key={project.id} sb={sb} userId={session.user.id} email={email} project={project}
      switcher={(rail) => (
        <ProjectSwitcher sb={sb} projects={projects!} current={project} templates={usage?.templates ?? []} usage={usage} rail={rail}
          onChoose={chooseProject} onChanged={(id) => void projectsChanged(id)} />
      )}
      usage={usage} usageError={usageError} refreshUsage={refreshUsage}
      onSignOut={signOut} signOutError={signOutError} />
  )
}

type WorkspaceProps = {
  sb: SupabaseClient; userId: string; email: string; project: Project
  switcher: (rail: boolean) => React.ReactNode
  usage: Usage | null; usageError: string; refreshUsage: () => void
  onSignOut: () => void; signOutError: string
}

const BAR_ICON = cn('grid size-10 shrink-0 place-items-center rounded-lg text-graphite hover:bg-ink/[0.05] hover:text-ink',
  '[&>svg]:size-[18px]', FOCUS)

/** One project: sidebar, the page, and the one chat column (the Chats conversation, or docked beside a page). */
function Workspace({ sb, userId, email, project, switcher, usage, usageError, refreshUsage, onSignOut, signOutError }: WorkspaceProps) {
  const route = matchApp(usePath()) ?? CHATS
  const onChats = route.page === 'chats'
  const onLearn = route.page === 'learn'  // no docked chat on Learn (§3.7.1)
  const chat = useChatState(sb, project.id, userId, !onChats)
  const { select, refresh } = chat
  const dock = useDockPrefs()
  const wide = useMedia('(min-width: 1024px)')
  const tablet = useMedia('(min-width: 768px)')
  const [rail, setRail] = useState(() => {
    const saved = readPref(PREFS.sidebar)
    return saved ? saved === 'rail' : window.innerWidth < 1024  // tablets start on the icon rail
  })
  const [chatsPref, setChatsPref] = useState(() => readPref(PREFS.chats))
  const chatsOpen = chatsPref ? chatsPref === 'open' : wide  // tablets start without the panel
  const [menu, setMenu] = useState(false)
  const [threads, setThreads] = useState(false)
  const [sheet, setSheet] = useState(false)  // the docked chat as a drawer or sheet, below lg
  const [unread, setUnread] = useState(false)
  const pillShown = useRef(false)

  // The Chats URL names the thread; the docked chat keeps whichever thread is active.
  useEffect(() => { if (onChats) select(route.chatId) }, [onChats, route.chatId, select])
  // Overlays belong to their breakpoint: widening past it would leave them over the wider layout.
  useEffect(() => { if (tablet) { setMenu(false); setThreads(false) } }, [tablet])
  useEffect(() => { if (wide || onChats) setSheet(false) }, [wide, onChats])
  useEffect(() => { pillShown.current = !onChats && dock.minimized }, [onChats, dock.minimized])

  const open = (id: string | null) => (onChats ? navigate(chatPath(id)) : select(id))
  const toggleRail = () => { writePref(PREFS.sidebar, rail ? 'full' : 'rail'); setRail(!rail) }
  const toggleChats = () => { const to = chatsOpen ? 'closed' : 'open'; writePref(PREFS.chats, to); setChatsPref(to) }
  const covered = sheet && !wide ? true : undefined  // the sheet is modal: the rest is inert behind it

  let page: React.ReactNode = null
  if (route.page === 'learn') {
    page = <Learn sb={sb} project={project} userId={userId} email={email} usage={usage} chatId={route.chatId}
      onTurnDone={refreshUsage} />
  } else if (route.page === 'kb') page = <KnowledgeBase sb={sb} project={project} usage={usage} refreshUsage={refreshUsage} email={email} />
  else if (route.page === 'plan') page = <Plan />
  else if (route.page === 'settings') page = <Settings dock={dock} sb={sb} email={email} plan={usage?.plan} onSignOut={onSignOut} />
  else if (route.page === 'profile') {
    page = <Profile email={email} usage={usage} usageError={usageError} onSignOut={onSignOut} signOutError={signOutError} />
  }

  return (
    <div className="flex h-dvh overflow-hidden bg-paper text-ink">
      <div inert={covered} className={cn('hidden shrink-0 border-r md:block', rail ? 'w-14' : 'w-62')}>
        <Sidebar page={route.page} chatId={chat.chatId} email={email} rail={rail} onToggleRail={toggleRail}
          switcher={switcher(rail)} />
      </div>
      <div className="flex min-w-0 flex-1 flex-col">
        <div inert={covered} className={cn('flex h-12 shrink-0 items-center gap-1 border-b bg-paper px-2',
          onChats ? 'md:hidden' : 'lg:hidden md:px-4')}>
          <button type="button" className={cn(BAR_ICON, 'md:hidden')} aria-label="Menu" aria-expanded={menu}
            onClick={() => setMenu(true)}><Menu /></button>
          <p className="min-w-0 flex-1 truncate px-1 text-sm font-medium text-ink">
            {onChats ? (chat.active?.title ?? 'New chat') : project.name}</p>
          {onLearn ? null : onChats ? <>
            <button type="button" className={BAR_ICON} aria-label="Chats" aria-expanded={threads}
              onClick={() => setThreads(true)}><PanelRight /></button>
            <button type="button" className={BAR_ICON} aria-label="New chat" onClick={() => open(null)}><SquarePen /></button>
          </> : (
            <Button variant="outline" className="bg-card" aria-expanded={sheet} onClick={() => setSheet(true)}>
              <MessageCircle />Chat</Button>
          )}
        </div>
        <div inert={covered} className="contents"><LimitsNotice usage={usage} /></div>
        <div className="flex min-h-0 flex-1">
          {onChats
            ? <h1 key="title" className="sr-only">Chats</h1>
            : <main key="page" inert={covered} className="min-w-0 flex-1 overflow-y-auto bg-card">{page}</main>}
          {/* Kept mounted (hidden) on Learn, so the thread and its draft are still there afterwards. */}
          <div className={onLearn ? 'hidden' : 'contents'}>
          <ChatColumn key="chat" sb={sb} chat={chat} docked={!onChats} sheetOpen={sheet} onCloseSheet={() => setSheet(false)}
            dock={dock} onOpen={open} chatsOpen={chatsOpen} onToggleChats={toggleChats} onExpand={() => { setSheet(false); navigate(chatPath(chat.chatId)) }}>
            <ChatPane sb={sb} projectId={project.id} userId={userId} chatId={chat.chatId} projectName={project.name}
              projectPrompts={project.starter_prompts} allowance={usage?.messages} email={email}
              onChatCreated={(id) => (onChats ? navigate(chatPath(id), { replace: true }) : select(id))}
              onTurnDone={() => { void refresh(); refreshUsage() }}
              onReply={() => { if (pillShown.current) setUnread(true) }} />
          </ChatColumn>
          </div>
          {onChats && <Threads sb={sb} chat={chat} onOpen={open} open={chatsOpen} />}
        </div>
      </div>
      {sheet && !wide && <div aria-hidden="true" className="fixed inset-0 z-30 bg-ink/15 dark:bg-black/50" onClick={() => setSheet(false)} />}
      {!onChats && !onLearn && dock.minimized && (
        <ChatPill title={chat.active?.title ?? 'New chat'} unread={unread}
          onOpen={() => { setUnread(false); dock.setMinimized(false) }} />
      )}
      <Drawer open={menu} onOpenChange={setMenu} title="Menu" className="flex flex-col md:hidden">
        <Sidebar page={route.page} chatId={chat.chatId} email={email} rail={false} onNavigate={() => setMenu(false)}
          switcher={switcher(false)} />
      </Drawer>
      {onChats && <ThreadsDrawer sb={sb} chat={chat} onOpen={open} open={threads} onOpenChange={setThreads} />}
    </div>
  )
}
