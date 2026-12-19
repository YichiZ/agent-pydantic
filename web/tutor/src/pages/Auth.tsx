import { useState } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { ForgotPasswordForm } from '@/components/forgot-password-form'
import { LoginForm } from '@/components/login-form'
import { SignUpForm } from '@/components/sign-up-form'

type View = 'sign-in' | 'sign-up' | 'forgot'

/** Signed-out page. No router: the view is plain state. Recovery (update password) lives in App. */
export function Auth({ sb }: { sb: SupabaseClient }) {
  const [view, setView] = useState<View>('sign-in')
  const signIn = () => setView('sign-in')
  return (
    <main className="flex min-h-svh items-center justify-center p-4">
      {view === 'sign-in' && <LoginForm sb={sb} onSignUp={() => setView('sign-up')} onForgot={() => setView('forgot')} />}
      {view === 'sign-up' && <SignUpForm sb={sb} onSignIn={signIn} />}
      {view === 'forgot' && <ForgotPasswordForm sb={sb} onSignIn={signIn} />}
    </main>
  )
}
