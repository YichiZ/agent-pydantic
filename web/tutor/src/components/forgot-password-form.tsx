import { useState, type FormEvent } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { AuthHeader, authLinkClass } from '@/components/auth-shell'
import { oneLine } from '@/lib/chats'
import { Link } from '@/components/link'
import { PATHS } from '@/lib/route'

export function ForgotPasswordForm({ sb }: { sb: SupabaseClient }) {
  const [email, setEmail] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [sent, setSent] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    // The link lands on the app root; supabase-js reads it and emits PASSWORD_RECOVERY (see App).
    const { error } = await sb.auth.resetPasswordForEmail(email.trim(), { redirectTo: window.location.origin })
    setBusy(false)
    if (error) setError(oneLine(error.message))
    else setSent(true)
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-6">
      <AuthHeader title="Reset your password" subtitle="We’ll email you a link to choose a new one." />
      {sent ? (
        <p role="status" className="rounded-lg border bg-white p-4 text-sm">Check your email for a reset link.</p>
      ) : (
        <>
          <div className="flex flex-col gap-2">
            <Label htmlFor="email">Email</Label>
            <Input id="email" type="email" autoComplete="email" required value={email} className="h-11 bg-white"
              onChange={(e) => setEmail(e.target.value)} />
          </div>
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <Button type="submit" disabled={busy} className="h-11 w-full">{busy ? 'Sending…' : 'Send reset email'}</Button>
        </>
      )}
      <p className="text-center text-sm text-graphite">
        Remembered it? <Link to={PATHS.login} className={authLinkClass}>Log in</Link>
      </p>
    </form>
  )
}
