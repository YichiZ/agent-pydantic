import type { SupabaseClient } from '@supabase/supabase-js'
import { AuthShell } from '@/components/auth-shell'
import { ForgotPasswordForm } from '@/components/forgot-password-form'
import { LoginForm } from '@/components/login-form'
import { WaitlistForm } from '@/components/waitlist-form'
import { PATHS, usePath } from '@/lib/route'

/** Signed-out pages: the form follows the path (/login, /signup, /forgot-password). Recovery lives in App. */
export function Auth({ sb }: { sb: SupabaseClient }) {
  const path = usePath()
  return (
    <AuthShell>
      {path === PATHS.signup ? <WaitlistForm sb={sb} />
        : path === PATHS.forgot ? <ForgotPasswordForm sb={sb} />
        : <LoginForm sb={sb} />}
    </AuthShell>
  )
}
