import { useState, type FormEvent } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Button } from '@/components/ui/button'
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { deleteMyAccount } from '@/lib/projects'

/** The rule users see on Settings and Profile, except premium ones, who are never deleted (design doc §4.7). */
export const INACTIVE_RULE = 'Free accounts with no activity for 45 days are deleted. We email you a week before, and opening the app keeps your account.'

/** Settings → Delete my account: typing the account's email confirms; the clean-up job deletes it within a day. */
export function DeleteAccount({ sb, email, onSignOut }: { sb: SupabaseClient; email: string; onSignOut: () => void }) {
  const [open, setOpen] = useState(false)
  const [typed, setTyped] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const matches = typed.trim().toLowerCase() === email.toLowerCase() && email !== ''

  function show(o: boolean) {
    if (done && !o) return onSignOut()  // nothing left to do here once the request is in
    setOpen(o)
    if (o) { setTyped(''); setError('') }
  }

  async function confirm(e: FormEvent) {
    e.preventDefault()
    if (!matches || busy) return
    setBusy(true)
    try {
      await deleteMyAccount(sb)
      setDone(true)
    } catch (err) {
      setError(`Your account wasn't deleted: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <Button variant="destructive" onClick={() => show(true)}>Delete my account</Button>
      <Dialog open={open} onOpenChange={show}>
        <DialogContent>
          {done ? <>
            <DialogHeader>
              <DialogTitle>Your account will be deleted</DialogTitle>
              <DialogDescription>
                It goes at the next daily clean-up, within a day. You'll be signed out now.
              </DialogDescription>
            </DialogHeader>
            <DialogFooter>
              <Button onClick={onSignOut}>Sign out</Button>
            </DialogFooter>
          </> : (
            <form onSubmit={confirm} className="flex flex-col gap-4">
              <DialogHeader>
                <DialogTitle>Delete your account?</DialogTitle>
                <DialogDescription>
                  Your projects, chats, quiz history and uploaded files will be deleted within a day. This can't be
                  undone.
                </DialogDescription>
              </DialogHeader>
              <div className="flex flex-col gap-2">
                <Label htmlFor="confirm-email">Type <span className="font-medium text-ink">{email}</span> to confirm</Label>
                <Input id="confirm-email" type="email" autoComplete="off" spellCheck={false} value={typed}
                  onChange={(e) => setTyped(e.target.value)} />
              </div>
              {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
              <DialogFooter>
                <Button type="button" variant="outline" onClick={() => show(false)}>Cancel</Button>
                <Button type="submit" variant="destructive" disabled={!matches || busy}>
                  {busy ? 'Deleting…' : 'Delete my account'}
                </Button>
              </DialogFooter>
            </form>
          )}
        </DialogContent>
      </Dialog>
    </>
  )
}
