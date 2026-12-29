import { useState } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Plus } from 'lucide-react'
import { LinkInput, linksEnabled, useLinks } from '@/components/kb/LinkInput'
import { PdfDrop, UploadList, usePdfUploads } from '@/components/kb/PdfUploads'
import { Button } from '@/components/ui/button'
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger,
} from '@/components/ui/dialog'
import type { Source } from '@/lib/kb'
import { filesLeft, kbLeft, type Usage } from '@/lib/limits'
import { linkDeps } from '@/lib/links'
import { uploadDeps } from '@/lib/uploads'

/** + Add Sources (design doc §3.4): PDFs and links. Closes once every file is uploaded and every link queued. */
export function AddSourcesDialog({ sb, projectId, sources, usage, onAdded }: {
  sb: SupabaseClient; projectId: string; sources: Source[]; usage: Usage | null; onAdded: () => void
}) {
  const [open, setOpen] = useState(false)
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button className="h-10 shrink-0 px-3.5"><Plus />Add Sources</Button>
      </DialogTrigger>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg">
        {/* Mounted only while open, so a closed dialog starts empty next time. */}
        {open && <AddSources sb={sb} projectId={projectId} sources={sources} usage={usage}
          onDone={(close) => { onAdded(); if (close) setOpen(false) }} onCancel={() => setOpen(false)} />}
      </DialogContent>
    </Dialog>
  )
}

function AddSources({ sb, projectId, sources, usage, onDone, onCancel }: {
  sb: SupabaseClient; projectId: string; sources: Source[]; usage: Usage | null
  onDone: (close: boolean) => void; onCancel: () => void
}) {
  const uploads = usePdfUploads(sources, usage)
  const links = useLinks(sources, usage)
  const deps = uploadDeps(sb, projectId)
  const ldeps = linkDeps(sb, projectId)
  const running = uploads.running || links.running
  const failed = uploads.failed || links.failed
  // Close once nothing is left failed; a Try again that fixes the last failure closes too.
  const others = (key: string) => uploads.items.some((i) => i.key !== key && i.phase === 'failed')
    || links.rows.some((r) => r.url !== key && r.phase === 'failed')
  async function addAll() {
    const pdfs = await uploads.run(deps)
    const urls = await links.run(ldeps)
    onDone(pdfs && urls && !failed)
  }
  return (
    <div className="flex flex-col gap-4">
      <DialogHeader>
        <DialogTitle className="font-serif text-xl">Add Sources</DialogTitle>
        <DialogDescription>
          {linksEnabled ? 'PDFs and links are' : 'PDFs are'} indexed in the background. You can close this once they're added.
        </DialogDescription>
      </DialogHeader>
      {usage && <p className="text-xs text-graphite tabular-nums">{usage.kb_bytes.max !== null && 'Text: '}{kbLeft(usage.kb_bytes)} · {filesLeft(usage.file_bytes)}</p>}
      <PdfDrop onFiles={uploads.add} disabled={running} />
      <UploadList uploads={uploads} onRetry={async (key) => onDone(await uploads.retry(key, deps) && !others(key))} />
      <LinkInput links={links} disabled={uploads.running}
        onRetry={async (url) => onDone(await links.retry(url, ldeps) && !others(url))} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onCancel}>{failed ? 'Close' : 'Cancel'}</Button>
        <Button type="button" disabled={running || uploads.ready.length + links.ready.length === 0}
          onClick={() => void addAll()}>
          {running ? 'Adding…' : 'Add & Index'}
        </Button>
      </DialogFooter>
    </div>
  )
}
