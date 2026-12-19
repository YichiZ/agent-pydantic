import { useState } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Plus } from 'lucide-react'
import { PdfDrop, UploadList, usePdfUploads } from '@/components/kb/PdfUploads'
import { Button } from '@/components/ui/button'
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger,
} from '@/components/ui/dialog'
import type { Source } from '@/lib/kb'
import { filesLeft, kbLeft, type Usage } from '@/lib/limits'
import { uploadDeps } from '@/lib/uploads'

/** + Add Sources (design doc §3.4): PDFs only in this step. Closes once every file is uploaded and queued. */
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
  const deps = uploadDeps(sb, projectId)
  return (
    <div className="flex flex-col gap-4">
      <DialogHeader>
        <DialogTitle className="font-serif text-xl">Add Sources</DialogTitle>
        <DialogDescription>
          PDFs are indexed in the background. You can close this once they're uploaded.
        </DialogDescription>
      </DialogHeader>
      {usage && <p className="text-xs text-graphite tabular-nums">{kbLeft(usage.kb_bytes)} · {filesLeft(usage.file_bytes)}</p>}
      <PdfDrop onFiles={uploads.add} disabled={uploads.running} />
      <UploadList uploads={uploads} onRetry={async (key) => onDone(await uploads.retry(key, deps) && !uploads.items.some(
        (i) => i.key !== key && i.phase === 'failed'))} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onCancel}>{uploads.failed ? 'Close' : 'Cancel'}</Button>
        <Button type="button" disabled={uploads.running || uploads.ready.length === 0}
          onClick={async () => onDone(await uploads.run(deps) && !uploads.failed)}>
          {uploads.running ? 'Adding…' : 'Add & Index'}
        </Button>
      </DialogFooter>
    </div>
  )
}
