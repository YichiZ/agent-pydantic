import { useCallback, useEffect, useRef, useState } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { ArrowUpRight, Download, EyeOff, FileText, Link2, MoreHorizontal, Pencil, RefreshCw, RotateCcw, Search, Trash2 } from 'lucide-react'
import { SupportLink } from '@/components/SupportLink'
import { AddSourcesDialog } from '@/components/kb/AddSourcesDialog'
import { SourceEditDialog, type SourceEdit } from '@/components/kb/SourceEditDialog'
import { Page } from '@/components/shell/Page'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/menu'
import type { Project } from '@/lib/chats'
import { groupSources, indexedAt, isStarter, kbCounts, sourceStatus, sourceSubtitle, type Source } from '@/lib/kb'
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
// Columns appear once the list is wide enough (a container query: the docked chat changes the width, not the window).
const ROW = 'grid grid-cols-[1.25rem_minmax(0,1fr)_auto] items-start gap-x-3 @2xl:grid-cols-[1.25rem_minmax(0,1fr)_12rem_4.5rem_10.5rem] @2xl:items-center'
const ACTION = cn('inline-flex h-8 items-center whitespace-nowrap gap-1.5 rounded-lg px-2 text-[13px] text-graphite transition-colors',
  'hover:bg-ink/[0.05] hover:text-ink [&>svg]:size-3.5', FOCUS)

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
      <p className="text-ink">{project.name}{sources && <> · {kbCounts(sources)}</>}</p>
      {usage && <p className="tabular-nums">{kbLeft(usage.kb_bytes)} · {filesLeft(usage.file_bytes)}</p>}
    </>}>
      <div className="flex items-center gap-3">
      <label className={cn('flex h-10 min-w-0 max-w-sm flex-1 items-center gap-2 rounded-lg border border-input bg-white px-3',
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

      <div className="@container mt-8 flex flex-col gap-10">
        {g.added.length > 0 && (
          <Group title="Added by you" rows={g.added} actions={actions} usage={usage} email={email} />
        )}
        {(g.starter.length > 0 || g.hidden > 0) && (
          <Group title={`${project.name} · Starter`} rows={g.starter} actions={actions} usage={usage} email={email}
            footer={g.hidden > 0 && (
              <button type="button" onClick={() => act(() => restoreStarterSources(sb, project.id))}
                className={cn(ACTION, '-ml-2 mt-3 text-pine hover:text-pine')}>
                <RotateCcw />Restore starter lessons ({g.hidden} hidden)
              </button>
            )} />
        )}
      </div>
      <SourceEditDialog sb={sb} edit={edit} onClose={() => setEdit(null)} onDone={changed} />
    </Page>
  )
}

function Group({ title, rows, footer, ...rest }: {
  title: string; rows: Source[]; actions: Actions; usage: Usage | null; email: string; footer?: React.ReactNode
}) {
  const id = `group-${title.replace(/\W+/g, '-').toLowerCase()}`
  return (
    <section aria-labelledby={id}>
      <h2 id={id} className="flex items-baseline gap-2 text-sm font-medium text-ink">
        {title}<span className="text-xs font-normal text-graphite tabular-nums">{rows.length}</span>
      </h2>
      <div aria-hidden="true" className={cn(ROW, 'mt-3 hidden border-b border-border pb-2 text-xs text-graphite @2xl:grid')}>
        <span /><span>Name</span><span>Status</span><span>Last indexed</span><span />
      </div>
      <ul className="border-b border-border @2xl:border-t-0 [&>li+li]:border-t [&>li+li]:border-border/70 max-@2xl:mt-2 max-@2xl:border-t">
        {rows.map((s) => <Row key={s.id} source={s} {...rest} />)}
      </ul>
      {footer}
    </section>
  )
}

function Row({ source: s, actions, usage, email }: { source: Source; actions: Actions; usage: Usage | null; email: string }) {
  const Icon = s.kind === 'pdf' ? FileText : Link2
  const failed = s.status === 'failed'
  const status = (
    <span className={cn('inline-flex items-center gap-1.5 text-[13px] tabular-nums', failed ? 'text-red-pencil' : 'text-graphite')}>
      <span aria-hidden="true" className={cn('size-1.5 rounded-full',
        s.status === 'ready' ? 'bg-pine/70' : failed ? 'bg-red-pencil' : 'bg-highlighter')} />
      {sourceStatus(s)}
    </span>
  )
  const indexed = <span className="text-[13px] text-graphite tabular-nums">{shortDate(indexedAt(s))}</span>
  return (
    <li className={cn(ROW, 'py-3')}>
      <Icon aria-label={s.kind === 'pdf' ? 'PDF' : 'Link'} className="mt-0.5 size-4 text-graphite @2xl:mt-0" />
      <div className="min-w-0">
        <p className="truncate text-sm text-ink" title={s.name}>{s.name}</p>
        <p className="truncate text-xs text-graphite">{sourceSubtitle(s)}</p>
        {failed && !isStarter(s) && <p className="mt-1 text-xs text-red-pencil">{failureReason(s, usage)}{' '}
          <SupportLink subject={`Tutor: source ${s.id} failed`} email={email} className="text-xs" /></p>}
        <p className="mt-1.5 flex flex-wrap items-center gap-x-3 @2xl:hidden">{status}{indexed}</p>
      </div>
      <span className="hidden @2xl:block">{status}</span>
      <span className="hidden @2xl:block">{indexed}</span>
      {isStarter(s) && (
        <div className="-mr-2 flex items-center justify-end gap-0.5">
          {s.kind === 'web' && s.origin && (
            <a href={s.origin} target="_blank" rel="noreferrer" className={ACTION} aria-label={`Open lesson ${s.name} (new tab)`}
              title="Open lesson">
              <span className="hidden @md:inline">Open lesson</span><ArrowUpRight />
            </a>
          )}
          <button type="button" onClick={() => actions.hide(s)} className={ACTION} aria-label={`Hide ${s.name}`} title="Hide (restorable)">
            <EyeOff /><span className="hidden @md:inline">Hide</span>
          </button>
        </div>
      )}
      {!isStarter(s) && <OwnActions source={s} actions={actions} />}
    </li>
  )
}

/** Retry (a failed PDF) or Refresh (a failed link), Open URL (a link), Download (a PDF, or a link once indexed), and
 * Refresh (a ready link) / Rename / Delete under ⋯. */
function OwnActions({ source: s, actions }: { source: Source; actions: Actions }) {
  const link = s.kind === 'web'
  const failed = s.status === 'failed'
  const Again = link ? RefreshCw : RotateCcw
  const again = link ? 'Refresh' : 'Retry'
  const file = link ? !!s.meta?.indexed_at : !!s.origin
  return (
    <div className="-mr-2 flex items-center justify-end gap-0.5">
      {failed && (
        <button type="button" onClick={() => actions.retry(s)} className={cn(ACTION, 'text-pine hover:text-pine')}
          aria-label={`${again} ${s.name}`} title={link ? 'Fetch the page again' : 'Retry indexing'}>
          <Again /><span className="hidden @md:inline">{again}</span>
        </button>
      )}
      {link && s.origin && (
        <a href={s.origin} target="_blank" rel="noreferrer" className={ACTION} aria-label={`Open ${s.name} (new tab)`}
          title="Open URL">
          <span className={cn('hidden', !failed && '@md:inline')}>Open URL</span><ArrowUpRight />
        </a>
      )}
      {file && (
        <button type="button" onClick={() => actions.download(s)} className={ACTION} aria-label={`Download ${s.name}`}
          title={link ? 'Download the saved copy (Markdown)' : 'Download'}>
          <Download /><span className={cn('hidden', !failed && !link && '@md:inline')}>Download</span>
        </button>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger aria-label={`More for ${s.name}`} className={cn(ACTION, 'aria-expanded:bg-ink/[0.05]')}>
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
  )
}
