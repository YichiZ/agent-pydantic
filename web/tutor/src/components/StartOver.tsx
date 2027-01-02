import { useState } from 'react'
import { Undo2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

/** Start over, after a confirmation: clears the session's conversation. Stays open with the error if it fails. */
export function StartOver({ onConfirm }: { onConfirm: () => Promise<void> }) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function confirm() {
    setBusy(true)
    setError('')
    try {
      await onConfirm()
      setOpen(false)
    } catch (e) {
      setError((e as Error).message)
    }
    setBusy(false)
  }

  return (
    <>
      <button type="button" onClick={() => { setError(''); setOpen(true) }}
        className={cn('-mr-2 flex h-9 shrink-0 items-center gap-1.5 rounded-lg px-2 text-sm text-graphite hover:bg-ink/[0.05] hover:text-ink pointer-coarse:h-10', FOCUS)}>
        <Undo2 aria-hidden="true" className="size-4" />Start over</button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Start this chapter over?</DialogTitle>
            <DialogDescription>The whole conversation is cleared. This can't be undone.</DialogDescription>
          </DialogHeader>
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button type="button" variant="destructive" disabled={busy} onClick={() => void confirm()}>Start over</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
