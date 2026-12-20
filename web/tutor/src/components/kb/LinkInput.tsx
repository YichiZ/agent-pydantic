import { useState } from 'react'
import { Check, Link2, LoaderCircle, RotateCcw } from 'lucide-react'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import type { Source } from '@/lib/kb'
import type { Usage } from '@/lib/limits'
import { addLinks, checkLinks, type LinkDeps } from '@/lib/links'
import type { UploadPatch } from '@/lib/uploads'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

type Progress = UploadPatch & { sourceId?: string }

/** The Links box of an Add Sources or New project dialog: its lines, their checks, and Add & Index. Progress is kept per
 * URL, so a line that was added shows how it went rather than "already in this project". */
export function useLinks(sources: Source[], usage: Usage | null) {
  const [text, setText] = useState('')
  const [progress, setProgress] = useState<Record<string, Progress>>({})
  const [running, setRunning] = useState(false)
  const rows = checkLinks(text, sources, usage).map((c) => {
    const p = progress[c.url]
    return p ? { url: c.url, ...p, error: p.phase === 'failed' ? p.error : undefined } : { ...c, phase: 'waiting' as const }
  })
  const ready = rows.filter((r) => r.phase === 'waiting' && !r.error)
  const patch = (url: string, p: UploadPatch) => setProgress((all) => ({ ...all, [url]: { ...all[url], ...p } }))

  async function go(items: { key: string; url: string; sourceId?: string }[], deps: LinkDeps): Promise<boolean> {
    if (!items.length) return true
    setRunning(true)
    let ok = true
    try {
      await addLinks(items, deps, (key, p) => { if (p.phase === 'failed') ok = false; patch(key, p) })
    } finally {
      setRunning(false)
    }
    return ok
  }

  return {
    text, setText, rows, ready, running,
    failed: rows.some((r) => r.phase === 'failed'),
    /** Add & Index every line that passes its checks; true when all of them made it. */
    run: (deps: LinkDeps) => go(ready.map((r) => ({ key: r.url, url: r.url })), deps),
    retry: (url: string, deps: LinkDeps) => go([{ key: url, url, sourceId: progress[url]?.sourceId }], deps),
  }
}

const PHASE: Record<string, string> = { uploading: 'Adding…', indexing: 'Added, starting indexing…', done: 'Added · indexing' }

/** Off with VITE_LINKS=off, e.g. while the agent's sandbox can't reach the open web (Daytona's lower tiers allow only
 * a few hosts). */
export const linksEnabled = import.meta.env.VITE_LINKS !== 'off'

/** The textarea and, under it, every line with something to say (a refusal or its progress), with Try again on a
 * failed one. A valid line waiting for Add & Index is already readable in the box. */
export function LinkInput({ links, onRetry, disabled }: {
  links: ReturnType<typeof useLinks>; onRetry: (url: string) => void; disabled?: boolean
}) {
  const rows = links.rows.filter((r) => r.error || r.phase !== 'waiting')
  if (!linksEnabled) return null
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-baseline justify-between gap-3">
        <Label htmlFor="add-links">Links</Label>
        <span className="text-xs text-graphite">https links only, one per line</span>
      </div>
      <Textarea id="add-links" value={links.text} onChange={(e) => links.setText(e.target.value)}
        disabled={disabled || links.running} rows={2} spellCheck={false} autoComplete="off"
        placeholder="https://example.com/article" className="max-h-32 bg-white font-mono text-[13px] md:text-[13px]" />
      {rows.length > 0 && (
        <ul aria-label="Links to add" className="flex max-h-48 flex-col overflow-y-auto rounded-lg border border-border [&>li+li]:border-t [&>li+li]:border-border/70">
          {rows.map((r, i) => (
            <li key={`${i}-${r.url}`} className="flex items-start gap-2.5 px-3 py-2">
              <Link2 aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-graphite" />
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm text-ink" title={r.url}>{r.url}</p>
                {r.error && <p role="alert" className="mt-0.5 text-xs text-red-pencil">{r.error}</p>}
                {PHASE[r.phase] && (
                  <p className="mt-0.5 flex items-center gap-1 text-xs text-graphite">
                    {r.phase !== 'done' && <LoaderCircle aria-hidden="true" className="size-3 animate-spin" />}
                    {r.phase === 'done' && <Check aria-hidden="true" className="size-3 text-pine" />}
                    {PHASE[r.phase]}
                  </p>
                )}
              </div>
              {r.phase === 'failed' && (
                <button type="button" disabled={links.running} onClick={() => onRetry(r.url)}
                  className={cn('inline-flex h-7 shrink-0 items-center gap-1 rounded-md px-2 text-xs font-medium text-pine',
                    'hover:bg-pine/[0.07] disabled:opacity-50 [&>svg]:size-3', FOCUS)}>
                  <RotateCcw />Try again</button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
