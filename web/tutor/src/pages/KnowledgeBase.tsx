import { useCallback, useEffect, useState } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { ArrowUpRight, EyeOff, FileText, Link2, RotateCcw, Search } from 'lucide-react'
import { Page } from '@/components/shell/Page'
import type { Project } from '@/lib/chats'
import { groupSources, isStarter, kbCounts, sourceStatus, sourceSubtitle, type Source } from '@/lib/kb'
import { filesLeft, kbLeft, type Usage } from '@/lib/limits'
import { hideSource, listSources, restoreStarterSources } from '@/lib/projects'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

const THIS_YEAR = new Date().getFullYear()
/** "Dec 1", with the year only when it isn't this year. */
function shortDate(iso: string): string {
  const d = new Date(iso)
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', ...(d.getFullYear() !== THIS_YEAR && { year: 'numeric' }) })
}
// Columns appear once the list is wide enough (a container query: the docked chat changes the width, not the window).
const ROW = 'grid grid-cols-[1.25rem_minmax(0,1fr)_auto] items-start gap-x-3 @2xl:grid-cols-[1.25rem_minmax(0,1fr)_10rem_4.5rem_10.5rem] @2xl:items-center'
const ACTION = cn('inline-flex h-8 items-center whitespace-nowrap gap-1.5 rounded-lg px-2 text-[13px] text-graphite transition-colors',
  'hover:bg-ink/[0.05] hover:text-ink [&>svg]:size-3.5', FOCUS)

/** The project's sources (design doc §3.3): your own first, then the starter lessons; filter, hide and restore. */
export function KnowledgeBase({ sb, project, usage }: { sb: SupabaseClient; project: Project; usage: Usage | null }) {
  const [sources, setSources] = useState<Source[] | null>(null)
  const [filter, setFilter] = useState('')
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      setSources(await listSources(sb, project.id))
      setError('')
    } catch (e) {
      setError((e as Error).message)
    }
  }, [sb, project.id])
  useEffect(() => { void load() }, [load])

  async function act(run: () => Promise<unknown>) {
    try {
      await run()
    } catch (e) {
      setError((e as Error).message)
    }
    await load()
  }

  const g = groupSources(sources ?? [], filter)
  const empty = sources !== null && g.added.length + g.starter.length === 0
  return (
    <Page title="Knowledge Base" lede={<>
      <p className="text-ink">{project.name}{sources && <> · {kbCounts(sources)}</>}</p>
      {usage && <p className="tabular-nums">{kbLeft(usage.kb_bytes)} · {filesLeft(usage.file_bytes)}</p>}
    </>}>
      <label className={cn('flex h-10 w-full max-w-sm items-center gap-2 rounded-lg border border-input bg-white px-3',
        'focus-within:border-pine/50 focus-within:ring-3 focus-within:ring-pine/12')}>
        <Search aria-hidden="true" className="size-4 shrink-0 text-graphite" />
        <span className="sr-only">Filter sources</span>
        <input type="search" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter by name or site"
          className="min-w-0 flex-1 bg-transparent text-sm text-ink outline-none placeholder:text-graphite/80" />
      </label>

      {error && <p role="alert" className="mt-4 text-sm text-destructive">{error}</p>}
      {sources === null && !error && <p className="mt-8 text-sm text-graphite">Loading…</p>}
      {empty && <p className="mt-8 text-sm text-graphite">
        {filter ? `Nothing matches "${filter.trim()}".` : 'No sources in this project.'}</p>}

      <div className="@container mt-8 flex flex-col gap-10">
        {g.added.length > 0 && (
          <Group title="Added by you" rows={g.added} onHide={(s) => act(() => hideSource(sb, s.id))} />
        )}
        {(g.starter.length > 0 || g.hidden > 0) && (
          <Group title={`${project.name} · Starter`} rows={g.starter} onHide={(s) => act(() => hideSource(sb, s.id))}
            footer={g.hidden > 0 && (
              <button type="button" onClick={() => act(() => restoreStarterSources(sb, project.id))}
                className={cn(ACTION, '-ml-2 mt-3 text-pine hover:text-pine')}>
                <RotateCcw />Restore starter lessons ({g.hidden} hidden)
              </button>
            )} />
        )}
      </div>
    </Page>
  )
}

function Group({ title, rows, onHide, footer }: {
  title: string; rows: Source[]; onHide: (s: Source) => void; footer?: React.ReactNode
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
        {rows.map((s) => <Row key={s.id} source={s} onHide={() => onHide(s)} />)}
      </ul>
      {footer}
    </section>
  )
}

function Row({ source: s, onHide }: { source: Source; onHide: () => void }) {
  const Icon = s.kind === 'pdf' ? FileText : Link2
  const failed = s.status === 'failed'
  const status = (
    <span className={cn('inline-flex items-center gap-1.5 text-[13px] tabular-nums', failed ? 'text-red-pencil' : 'text-graphite')}>
      <span aria-hidden="true" className={cn('size-1.5 rounded-full',
        s.status === 'ready' ? 'bg-pine/70' : failed ? 'bg-red-pencil' : 'bg-highlighter')} />
      {sourceStatus(s)}
    </span>
  )
  const indexed = <span className="text-[13px] text-graphite tabular-nums">{shortDate(s.created_at)}</span>
  return (
    <li className={cn(ROW, 'py-3')}>
      <Icon aria-label={s.kind === 'pdf' ? 'PDF' : 'Link'} className="mt-0.5 size-4 text-graphite @2xl:mt-0" />
      <div className="min-w-0">
        <p className="truncate text-sm text-ink" title={s.name}>{s.name}</p>
        <p className="truncate text-xs text-graphite">{sourceSubtitle(s)}</p>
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
          <button type="button" onClick={onHide} className={ACTION} aria-label={`Hide ${s.name}`} title="Hide (restorable)">
            <EyeOff /><span className="hidden @md:inline">Hide</span>
          </button>
        </div>
      )}
    </li>
  )
}
