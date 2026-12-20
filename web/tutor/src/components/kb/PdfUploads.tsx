import { useRef, useState, type DragEvent } from 'react'
import { AlertTriangle, Check, FileText, FileUp, LoaderCircle, RotateCcw, X } from 'lucide-react'
import type { Source } from '@/lib/kb'
import { size, type Usage } from '@/lib/limits'
import { addAndIndex, checkFiles, type Check as FileCheck, type UploadDeps, type UploadPatch } from '@/lib/uploads'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

type Phase = 'waiting' | UploadPatch['phase']
export type Item = { key: string; file: File; phase: Phase; sourceId?: string; error?: string }

let seq = 0

/** The files chosen in an Add Sources or New project dialog, their checks, and Add & Index. */
export function usePdfUploads(sources: Source[], usage: Usage | null) {
  const [items, setItems] = useState<Item[]>([])
  const [running, setRunning] = useState(false)
  const waiting = items.filter((i) => i.phase === 'waiting')
  // Checked together, so removing a file can make room for the next one.
  const checks = new Map<string, FileCheck>(checkFiles(waiting.map((i) => i.file), sources, usage).map((c, n) => [waiting[n].key, c]))
  const ready = waiting.filter((i) => !checks.get(i.key)?.error)

  const patch = (key: string, p: UploadPatch) => setItems((all) => all.map((i) => (i.key === key ? { ...i, ...p } : i)))

  async function go(batch: Item[], deps: UploadDeps): Promise<boolean> {
    setRunning(true)
    let ok = true
    try {
      await addAndIndex(batch, deps, (key, p) => { if (p.phase === 'failed') ok = false; patch(key, p) })
    } finally {
      setRunning(false)
    }
    return ok
  }

  return {
    items, checks, running,
    /** Files waiting that pass every check. */
    ready,
    failed: items.some((i) => i.phase === 'failed'),
    add: (files: File[]) => setItems((all) => [...all, ...files.map((file) => ({ key: `f${++seq}`, file, phase: 'waiting' as const }))]),
    remove: (key: string) => setItems((all) => all.filter((i) => i.key !== key)),
    /** Add & Index every ready file; true when all of them made it. */
    run: (deps: UploadDeps) => go(ready, deps),
    retry: (key: string, deps: UploadDeps) => go(items.filter((i) => i.key === key), deps),
  }
}

/** Drop zone and multi-file picker; PDFs only (links have their own box, LinkInput). */
export function PdfDrop({ onFiles, disabled }: { onFiles: (files: File[]) => void; disabled?: boolean }) {
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const drop = (e: DragEvent) => {
    e.preventDefault()
    setOver(false)
    if (!disabled) onFiles([...e.dataTransfer.files])
  }
  return (
    <div onDragOver={(e) => { e.preventDefault(); if (!disabled) setOver(true) }} onDragLeave={() => setOver(false)} onDrop={drop}
      data-testid="pdf-drop"
      className={cn('flex flex-col items-center gap-1.5 rounded-xl border border-dashed px-4 py-6 text-center transition-colors',
        over ? 'border-pine bg-highlighter/25' : 'border-graphite/35 bg-paper', disabled && 'opacity-60')}>
      <FileUp aria-hidden="true" className="size-5 text-graphite" />
      <p className="text-sm text-ink">
        Drop PDFs here or{' '}
        <button type="button" disabled={disabled} onClick={() => input.current?.click()}
          className={cn('rounded-sm font-medium text-pine underline decoration-pine/30 underline-offset-3 hover:decoration-pine', FOCUS)}>
          choose files</button>
      </p>
      <p className="text-xs text-graphite">Up to 25 MB each</p>
      <input ref={input} type="file" multiple accept="application/pdf,.pdf" className="sr-only" tabIndex={-1}
        aria-label="Choose PDFs" disabled={disabled}
        onChange={(e) => { onFiles([...(e.target.files ?? [])]); e.target.value = '' }} />
    </div>
  )
}

const PHASE: Record<Phase, string> = {
  waiting: '', uploading: 'Uploading…', indexing: 'Uploaded, starting indexing…', done: 'Added · indexing', failed: '',
}

/** The chosen files: size, what happens to each, and per-file errors with Try again. */
export function UploadList({ uploads, onRetry }: {
  uploads: ReturnType<typeof usePdfUploads>; onRetry: (key: string) => void
}) {
  if (!uploads.items.length) return null
  return (
    <ul aria-label="Chosen files" className="flex max-h-56 flex-col overflow-y-auto rounded-lg border border-border [&>li+li]:border-t [&>li+li]:border-border/70">
      {uploads.items.map((it) => {
        const check = uploads.checks.get(it.key)
        const error = check?.error ?? (it.phase === 'failed' ? it.error : undefined)
        const busy = it.phase === 'uploading' || it.phase === 'indexing'
        return (
          <li key={it.key} className="flex items-start gap-2.5 px-3 py-2.5">
            <FileText aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-graphite" />
            <div className="min-w-0 flex-1">
              <p className="flex items-baseline gap-2">
                <span className="min-w-0 truncate text-sm text-ink" title={it.file.name}>{it.file.name}</span>
                <span className="shrink-0 text-xs text-graphite tabular-nums">{size(it.file.size)}</span>
              </p>
              {error && <p role="alert" className="mt-0.5 text-xs text-red-pencil">{error}</p>}
              {!error && check?.warning && (
                <p className="mt-0.5 flex items-center gap-1 text-xs text-graphite">
                  <AlertTriangle aria-hidden="true" className="size-3 shrink-0 text-ink/60" />{check.warning}</p>
              )}
              {PHASE[it.phase] && (
                <p className="mt-0.5 flex items-center gap-1 text-xs text-graphite">
                  {busy && <LoaderCircle aria-hidden="true" className="size-3 animate-spin" />}
                  {it.phase === 'done' && <Check aria-hidden="true" className="size-3 text-pine" />}
                  {PHASE[it.phase]}
                </p>
              )}
            </div>
            {it.phase === 'failed' && (
              <button type="button" disabled={uploads.running} onClick={() => onRetry(it.key)}
                className={cn('inline-flex h-7 shrink-0 items-center gap-1 rounded-md px-2 text-xs font-medium text-pine',
                  'hover:bg-pine/[0.07] disabled:opacity-50 [&>svg]:size-3', FOCUS)}>
                <RotateCcw />Try again</button>
            )}
            {(it.phase === 'waiting' || it.phase === 'failed') && !uploads.running && (
              <button type="button" onClick={() => uploads.remove(it.key)} aria-label={`Remove ${it.file.name}`}
                className={cn('grid size-7 shrink-0 place-items-center rounded-md text-graphite hover:bg-ink/[0.05] hover:text-ink', FOCUS)}>
                <X className="size-3.5" /></button>
            )}
          </li>
        )
      })}
    </ul>
  )
}
