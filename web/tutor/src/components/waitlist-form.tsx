import { useState, type FormEvent } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { AuthHeader, authLinkClass } from '@/components/auth-shell'
import { oneLine } from '@/lib/chats'
import { Link } from '@/components/link'
import { PATHS } from '@/lib/route'

/** /signup: accounts are by invitation, so a visitor leaves an email. The reply is the same for an email already on
 * the list (join_waitlist says nothing). */
export function WaitlistForm({ sb }: { sb: SupabaseClient }) {
  const [email, setEmail] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [joined, setJoined] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setError('')
    setBusy(true)
    const { error } = await sb.schema('tutor').rpc('join_waitlist', { address: email.trim() })
    setBusy(false)
    if (error) setError(oneLine(error.message))
    else setJoined(true)
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-6">
      <AuthHeader title="Join the waitlist" subtitle="Leave your email and we’ll send you an invite when there’s room." />
      {joined ? (
        <p role="status" className="rounded-lg border bg-white p-4 text-sm">You’re on the list. We’ll email your invite to {email.trim()}.</p>
      ) : (
        <>
          <div className="flex flex-col gap-2">
            <Label htmlFor="email">Email</Label>
            <Input id="email" type="email" autoComplete="email" required maxLength={254} value={email} className="h-11 bg-white"
              onChange={(e) => setEmail(e.target.value)} />
          </div>
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <Button type="submit" disabled={busy} className="h-11 w-full">{busy ? 'Joining…' : 'Join the waitlist'}</Button>
        </>
      )}
      <p className="text-center text-sm text-graphite">
        Already have an account? <Link to={PATHS.login} className={authLinkClass}>Log in</Link>
      </p>
    </form>
  )
}
