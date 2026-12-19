import { useState, type FormEvent } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { AuthHeader } from '@/components/auth-shell'
import { oneLine } from '@/lib/chats'

export function UpdatePasswordForm({ sb, onDone }: { sb: SupabaseClient; onDone: () => void }) {
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    const { error } = await sb.auth.updateUser({ password })
    setBusy(false)
    if (error) setError(oneLine(error.message))
    else onDone()
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-6">
      <AuthHeader title="Choose a new password" subtitle="At least 6 characters." />
      <div className="flex flex-col gap-2">
        <Label htmlFor="new-password">New password</Label>
        <Input id="new-password" type="password" autoComplete="new-password" required value={password}
          className="h-11 bg-white" onChange={(e) => setPassword(e.target.value)} />
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <Button type="submit" disabled={busy} className="h-11 w-full">{busy ? 'Saving…' : 'Save new password'}</Button>
    </form>
  )
}
