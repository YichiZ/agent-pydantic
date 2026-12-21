import { useState, type FormEvent } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { BookOpen } from 'lucide-react'
import { LinkInput, linksEnabled, useLinks } from '@/components/kb/LinkInput'
import { PdfDrop, UploadList, usePdfUploads } from '@/components/kb/PdfUploads'
import { Button } from '@/components/ui/button'
import { DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { left, limitMessage, projectsLeft, type Usage } from '@/lib/limits'
import { createProject, NAME_MAX, startFromTemplate, templateName } from '@/lib/projects'
import { linkDeps } from '@/lib/links'
import { uploadDeps } from '@/lib/uploads'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

/** New project (§3.1 Flow C): a name and optional PDFs and links, or Start from a course. Render inside an open DialogContent;
 * `onDone(id)` switches to the project once its files are uploaded and queued. */
export function NewProject({ sb, usage, templates, onDone, onCancel }: {
  sb: SupabaseClient; usage: Usage | null; templates: string[]; onDone: (id: string) => void; onCancel: () => void
}) {
  const [name, setName] = useState('')
  const [created, setCreated] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const uploads = usePdfUploads([], usage)
  const links = useLinks([], usage)
  const running = uploads.running || links.running
  const allowance = usage?.projects
  const none = !!allowance && left(allowance) === 0 && !created  // never for unlimited: left is Infinity

  async function create(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const id = created ?? await createProject(sb, name)
      setCreated(id)
      const pdfs = await uploads.run(uploadDeps(sb, id))
      const urls = await links.run(linkDeps(sb, id))
      if (pdfs && urls && !uploads.failed && !links.failed) onDone(id)
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function start(slug: string) {
    setBusy(true)
    try {
      onDone(await startFromTemplate(sb, slug))
    } catch (err) {
      setError((err as Error).message)
      setBusy(false)
    }
  }

  return (
    <form onSubmit={create} className="flex flex-col gap-4">
      <DialogHeader>
        <DialogTitle className="font-serif text-xl">New project</DialogTitle>
        <DialogDescription>
          {created ? 'Project created. Fix or remove the sources that failed, or open it now.'
            : `A project keeps its own sources and chats. Add ${linksEnabled ? 'PDFs and links' : 'PDFs'} now or later.`}
        </DialogDescription>
      </DialogHeader>
      <div className="flex flex-col gap-2">
        <Label htmlFor="new-project-name">Name</Label>
        <Input id="new-project-name" value={name} maxLength={NAME_MAX} required autoFocus disabled={!!created || none}
          placeholder="e.g. Distributed systems" onChange={(e) => setName(e.target.value)} />
      </div>
      <PdfDrop onFiles={uploads.add} disabled={busy || none} />
      <UploadList uploads={uploads} onRetry={(key) => { if (created) void uploads.retry(key, uploadDeps(sb, created)) }} />
      <LinkInput links={links} disabled={busy || none}
        onRetry={(url) => { if (created) void links.retry(url, linkDeps(sb, created)) }} />
      {allowance && (
        <p className={cn('text-xs tabular-nums', none ? 'text-red-pencil' : 'text-graphite')}>
          {none && allowance.resets_on
            ? limitMessage({ limit: 'projects', used: allowance.used, max: allowance.max ?? 0, resets_on: allowance.resets_on })
            : projectsLeft(allowance)}
        </p>
      )}
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {templates.length > 0 && !created && (
        <div className="border-t border-border pt-3">
          <p className="text-xs text-graphite">Or start from a course. This doesn't use a new project.</p>
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {templates.map((slug) => (
              <button key={slug} type="button" disabled={busy} onClick={() => void start(slug)}
                className={cn('inline-flex h-8 items-center gap-1.5 rounded-lg border border-border bg-white px-2.5 text-[13px] text-ink',
                  'hover:border-input hover:bg-ink/[0.03] disabled:opacity-50 [&>svg]:size-3.5 [&>svg]:text-pine', FOCUS)}>
                <BookOpen />Start from {templateName(slug)}
              </button>
            ))}
          </div>
        </div>
      )}
      <DialogFooter>
        <Button type="button" variant="outline" onClick={() => (created ? onDone(created) : onCancel())}>
          {created ? 'Open project' : 'Cancel'}</Button>
        <Button type="submit" disabled={busy || none || running || (!!created && uploads.ready.length + links.ready.length === 0)}>
          {busy ? 'Creating…' : created ? 'Add & Index' : 'Create project'}
        </Button>
      </DialogFooter>
    </form>
  )
}
