import { useCallback, useEffect, useId, useRef, useState } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import {
  AlertTriangle, ArrowUpRight, Download, EyeOff, FileText, Link2, LoaderCircle, MoreHorizontal, Pencil, RefreshCw, RotateCcw, Search, Trash2,
} from 'lucide-react'
import { AllowanceBar } from '@/components/AllowanceBar'
import { SupportLink } from '@/components/SupportLink'
import { AddSourcesDialog } from '@/components/kb/AddSourcesDialog'
import { SourceEditDialog, type SourceEdit } from '@/components/kb/SourceEditDialog'
import { Page, SectionTitle } from '@/components/shell/Page'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/menu'
import type { Project } from '@/lib/chats'
import { groupSources, indexedAt, isStarter, kbCounts, sourceFacts, sourceStatus, type Source } from '@/lib/kb'
import { filesLeft, kbLeft, type Usage } from '@/lib/limits'
import { hideSource, listSources, restoreStarterSources } from '@/lib/projects'
import { busyCount, downloadUrl, failureReason, indexSources, POLL_MS } from '@/lib/uploads'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

const THIS_YEAR = new Date().getFullYear()
/** "Dec 1", with the year only when it isn't this year. */
function shortDate(iso: string): string {
  const d = new Date(iso)
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', ...(d.getFullYear() !== THIS_YEAR && { year: 'numeric' }) })
}
const HOVER = 'text-graphite transition-colors hover:bg-ink/[0.06] hover:text-ink [&>svg]:size-4'
/** A row's icon button; bigger under a finger. */
const ACTION = cn('grid size-8 shrink-0 place-items-center rounded-lg pointer-coarse:size-10', HOVER, FOCUS)
const TEXT_ACTION = cn('inline-flex h-8 items-center gap-1.5 rounded-lg px-2 text-[13px] whitespace-nowrap pointer-coarse:h-10', HOVER, FOCUS)
/** With a mouse, a row's icons wait for hover, focus or their open menu; on touch they always show. */
const QUIET = cn('flex items-center transition-opacity pointer-fine:opacity-0 group-hover/row:opacity-100',
  'group-focus-within/row:opacity-100 has-aria-expanded:opacity-100')

type Props = { sb: SupabaseClient; project: Project; usage: Usage | null; refreshUsage: () => void; email: string }
/** What a row can do; starter rows only hide, the user's own sources download, rename, delete and retry (a link:
 * Refresh, which re-fetches the page the same way). */
type Actions = { hide: (s: Source) => void; edit: (e: SourceEdit) => void; download: (s: Source) => void; retry: (s: Source) => void }

/** The project's sources (design doc §3.3): your own first, then the starter lessons; add, filter, hide and restore.
 * Polls every 3 s while anything is pending or indexing. */
export function KnowledgeBase({ sb, project, usage, refreshUsage, email }: Props) {
  const [sources, setSources] = useState<Source[] | null>(null)
  const [filter, setFilter] = useState('')
  const [error, setError] = useState('')
  const [edit, setEdit] = useState<SourceEdit>(null)

  const load = useCallback(async () => {
    try {
      setSources(await listSources(sb, project.id))
      setError('')
    } catch (e) {
      setError((e as Error).message)
    }
  }, [sb, project.id])
  useEffect(() => { void load() }, [load])

  const busy = sources ? busyCount(sources) : 0
  const wasBusy = useRef(busy)
  useEffect(() => {
    if (busy < wasBusy.current) refreshUsage()  // something finished: its size now counts
    wasBusy.current = busy
  }, [busy, refreshUsage])
  const polling = busy > 0
  useEffect(() => {
    if (!polling) return
    const timer = setInterval(() => void load(), POLL_MS)
    return () => clearInterval(timer)
  }, [polling, load])

  async function act(run: () => Promise<unknown>) {
    try {
      await run()
    } catch (e) {
      setError((e as Error).message)
    }
    await load()
  }

  const changed = () => { void load(); refreshUsage() }
  const actions: Actions = {
    hide: (s) => act(() => hideSource(sb, s.id)),
    edit: setEdit,
    download: (s) => act(async () => window.location.assign(await downloadUrl(sb, s))),
    retry: (s) => act(() => indexSources(sb, [s.id])),
  }
  const g = groupSources(sources ?? [], filter)
  const empty = sources !== null && g.added.length + g.starter.length === 0
  return (
    <Page title="Knowledge Base" lede={<>
      <p>{project.name}{sources && <> · {kbCounts(sources)}</>}</p>
      {usage && <SpaceLeft usage={usage} />}
    </>}>
      <div className="flex items-center gap-3">
      <label className={cn('flex h-10 min-w-0 max-w-sm flex-1 items-center gap-2 rounded-lg border border-input bg-card px-3',
        'focus-within:border-pine/50 focus-within:ring-3 focus-within:ring-pine/12')}>
        <Search aria-hidden="true" className="size-4 shrink-0 text-graphite" />
        <span className="sr-only">Filter sources</span>
        <input type="search" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter by name or site"
          className="min-w-0 flex-1 bg-transparent text-sm text-ink outline-none placeholder:text-graphite/80" />
      </label>
      <span className="flex-1 max-sm:hidden" />
      <AddSourcesDialog sb={sb} projectId={project.id} sources={sources ?? []} usage={usage} onAdded={changed} />
      </div>

      {error && <p role="alert" className="mt-4 text-sm text-destructive">{error}</p>}
      {sources === null && !error && <p className="mt-8 text-sm text-graphite">Loading…</p>}
      {empty && <p className="mt-8 text-sm text-graphite">
        {filter ? `Nothing matches "${filter.trim()}".` : 'No sources in this project.'}</p>}

      <div className="mt-9 flex flex-col gap-10">
        {g.added.length > 0 && (
          <Group title="Added by you" rows={g.added} actions={actions} usage={usage} email={email} />
        )}
        {(g.starter.length > 0 || g.hidden > 0) && (
          <Group title={<><span className="sr-only">{project.name} · </span>Starter lessons</>} rows={g.starter} actions={actions} usage={usage} email={email}
            footer={g.hidden > 0 && (
              <button type="button" onClick={() => act(() => restoreStarterSources(sb, project.id))}
                className={cn(TEXT_ACTION, '-ml-2 mt-2 text-pine hover:text-pine')}>
                <RotateCcw />Restore starter lessons ({g.hidden} hidden)
              </button>
            )} />
        )}
      </div>
      <SourceEditDialog sb={sb} edit={edit} onClose={() => setEdit(null)} onDone={changed} />
    </Page>
  )
}

/** The two allowances side by side, each over its bar; one plain line when both are unlimited. */
function SpaceLeft({ usage: { kb_bytes: text, file_bytes: files } }: { usage: Usage }) {
  if (text.max === null && files.max === null) return <p>{kbLeft(text)}</p>
  return (
    <p className="mt-4 grid max-w-md grid-cols-2 gap-x-6 text-[13px] tabular-nums">
      <span className="flex flex-col gap-1.5"><span>Text: {kbLeft(text)}</span><AllowanceBar allowance={text} /></span>
      <span className="sr-only"> · </span>
      <span className="flex flex-col gap-1.5"><span>{filesLeft(files)}</span><AllowanceBar allowance={files} /></span>
    </p>
  )
}

function Group({ title, rows, footer, ...rest }: {
  title: React.ReactNode; rows: Source[]; actions: Actions; usage: Usage | null; email: string; footer?: React.ReactNode
}) {
  const id = useId()
  return (
    <section aria-labelledby={id}>
      <SectionTitle id={id}>{title}</SectionTitle>
      <ul className="mt-2">{rows.map((s) => <Row key={s.id} source={s} {...rest} />)}</ul>
      {footer}
    </section>
  )
}

/** Ready is the normal state, so it is said only to screen readers; the others lead the row's line. */
function Status({ source: s }: { source: Source }) {
  if (s.status === 'ready') return <span className="sr-only">{sourceStatus(s)}</span>
  const failed = s.status === 'failed'
  const Icon = failed ? AlertTriangle : LoaderCircle
  return (
    <span className={cn('inline-flex items-center gap-1.5 font-medium', failed ? 'text-red-pencil' : 'text-ink')}>
      <Icon aria-hidden="true" className={cn('size-3.5', !failed && 'animate-spin text-pine')} />{sourceStatus(s)}
    </span>
  )
}

function Row({ source: s, actions, usage, email }: { source: Source; actions: Actions; usage: Usage | null; email: string }) {
  const Icon = s.kind === 'pdf' ? FileText : Link2
  return (
    <li className={cn('group/row -mx-2 grid grid-cols-[1rem_minmax(0,1fr)_auto] items-start gap-x-3 rounded-lg px-2 py-2.5',
      'transition-colors hover:bg-ink/[0.03]')}>
      <Icon aria-label={s.kind === 'pdf' ? 'PDF' : 'Link'} className="mt-0.5 size-4 text-graphite/80" />
      <p className="truncate text-sm text-ink" title={s.name}>{s.name}</p>
      {/* No taller than the name, so the lines below keep the whole width. */}
      <div className="-my-1.5 -mr-1 flex items-center justify-end pointer-coarse:-my-2.5">
        {isStarter(s) ? <StarterActions source={s} actions={actions} /> : <OwnActions source={s} actions={actions} />}
      </div>
      <div className="col-span-2 col-start-2 mt-0.5 text-[13px]">
        <p className="flex flex-wrap gap-x-3 text-graphite tabular-nums">
          <Status source={s} />
          {sourceFacts(s).map((f) => <span key={f}>{f}</span>)}
          {!isStarter(s) && s.status === 'ready' && <span className="max-sm:hidden">Indexed {shortDate(indexedAt(s))}</span>}
        </p>
        {s.status === 'failed' && !isStarter(s) && <p className="mt-1 text-red-pencil">{failureReason(s, usage)}{' '}
          <SupportLink subject={`Tutor: source ${s.id} failed`} email={email} className="text-[13px]" /></p>}
      </div>
    </li>
  )
}

function StarterActions({ source: s, actions }: { source: Source; actions: Actions }) {
  return (
    <div className={QUIET}>
      {s.kind === 'web' && s.origin && (
        <a href={s.origin} target="_blank" rel="noreferrer" className={ACTION} aria-label={`Open lesson ${s.name} (new tab)`}
          title="Open lesson"><ArrowUpRight /></a>
      )}
      <button type="button" onClick={() => actions.hide(s)} className={ACTION} aria-label={`Hide ${s.name}`} title="Hide (you can restore it)">
        <EyeOff /></button>
    </div>
  )
}

/** Retry (a failed PDF) or Refresh (a failed link), which always shows; Open URL (a link), Download (a PDF, or a link
 * once indexed), and Refresh (a ready link) / Rename / Delete under ⋯. */
function OwnActions({ source: s, actions }: { source: Source; actions: Actions }) {
  const link = s.kind === 'web'
  const failed = s.status === 'failed'  // it needs a decision, so its icons don't wait for hover
  const Again = link ? RefreshCw : RotateCcw
  const again = link ? 'Refresh' : 'Retry'
  const file = link ? !!s.meta?.indexed_at : !!s.origin
  return <>
    {failed && (
      <button type="button" onClick={() => actions.retry(s)} className={cn(TEXT_ACTION, 'text-pine hover:text-pine')}
        aria-label={`${again} ${s.name}`} title={link ? 'Fetch the page again' : 'Retry indexing'}>
        <Again />{again}</button>
    )}
    <div className={failed ? 'flex items-center' : QUIET}>
      {link && s.origin && (
        <a href={s.origin} target="_blank" rel="noreferrer" className={ACTION} aria-label={`Open ${s.name} (new tab)`}
          title="Open URL"><ArrowUpRight /></a>
      )}
      {file && (
        <button type="button" onClick={() => actions.download(s)} className={ACTION} aria-label={`Download ${s.name}`}
          title={link ? 'Download the saved copy (Markdown)' : 'Download'}><Download /></button>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger aria-label={`More for ${s.name}`} title="More" className={cn(ACTION, 'aria-expanded:bg-ink/[0.06]')}>
          <MoreHorizontal />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="min-w-36">
          {link && s.status === 'ready' && (
            <DropdownMenuItem onSelect={() => actions.retry(s)}><RefreshCw />Refresh</DropdownMenuItem>
          )}
          <DropdownMenuItem onSelect={() => actions.edit({ kind: 'rename', source: s })}><Pencil />Rename</DropdownMenuItem>
          <DropdownMenuItem onSelect={() => actions.edit({ kind: 'delete', source: s })}
            className="text-red-pencil data-highlighted:bg-red-pencil/[0.07] [&_svg]:text-red-pencil">
            <Trash2 />Delete</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  </>
}
