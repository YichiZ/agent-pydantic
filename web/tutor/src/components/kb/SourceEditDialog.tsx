import { useState, type FormEvent } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Button } from '@/components/ui/button'
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import type { Source } from '@/lib/kb'
import { deleteSource, renameSource, SOURCE_NAME_MAX } from '@/lib/uploads'

export type SourceEdit = { kind: 'rename' | 'delete'; source: Source } | null

/** Rename or delete one of the user's own sources (§3.3); starter rows have neither. */
export function SourceEditDialog({ sb, edit, onClose, onDone }: {
  sb: SupabaseClient; edit: SourceEdit; onClose: () => void; onDone: () => void
}) {
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [shown, setShown] = useState<SourceEdit>(null)
  if (edit !== shown) {
    setShown(edit)
    setName(edit?.source.name ?? '')
    setError('')
  }

  async function confirm(e: FormEvent) {
    e.preventDefault()
    if (!edit) return
    setBusy(true)
    try {
      if (edit.kind === 'rename') await renameSource(sb, edit.source.id, name)
      else await deleteSource(sb, edit.source)
      onClose()
      onDone()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const deleting = edit?.kind === 'delete'
  return (
    <Dialog open={edit !== null} onOpenChange={(o) => { if (!o) onClose() }}>
      <DialogContent>
        <form onSubmit={confirm} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle className="break-words">{deleting ? `Delete ${edit?.source.name}?` : 'Rename source'}</DialogTitle>
            <DialogDescription>
              {deleting ? "Its passages and quiz history go too. This can't be undone." : `1 to ${SOURCE_NAME_MAX} characters.`}
            </DialogDescription>
          </DialogHeader>
          {!deleting && (
            <div className="flex flex-col gap-2">
              <Label htmlFor="source-name">Name</Label>
              <Input id="source-name" value={name} maxLength={SOURCE_NAME_MAX} required autoFocus
                onChange={(e) => setName(e.target.value)} />
            </div>
          )}
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
            <Button type="submit" variant={deleting ? 'destructive' : 'default'} disabled={busy}>
              {deleting ? 'Delete source' : 'Save'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
