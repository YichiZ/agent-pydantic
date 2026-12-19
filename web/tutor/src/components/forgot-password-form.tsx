import { useState, type FormEvent } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { oneLine } from '@/lib/chats'
import { LinkButton } from '@/components/link-button'

export function ForgotPasswordForm({ sb, onSignIn }: { sb: SupabaseClient; onSignIn: () => void }) {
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
    <form onSubmit={submit} className="flex w-full max-w-sm flex-col gap-4">
      <h1 className="text-xl font-semibold">Reset your password</h1>
      {sent ? (
        <p role="status" className="text-sm">Check your email for a reset link.</p>
      ) : (
        <>
          <div className="flex flex-col gap-2">
            <Label htmlFor="email">Email</Label>
            <Input id="email" type="email" autoComplete="email" required value={email}
              onChange={(e) => setEmail(e.target.value)} />
          </div>
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <Button type="submit" disabled={busy}>{busy ? 'Sending…' : 'Send reset email'}</Button>
        </>
      )}
      <p className="text-center text-sm">
        Remembered it? <LinkButton onClick={onSignIn}>Sign in</LinkButton>
      </p>
    </form>
  )
}
