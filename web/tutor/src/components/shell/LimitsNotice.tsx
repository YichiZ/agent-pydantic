import { useState } from 'react'
import { Link } from '@/components/link'
import { Button } from '@/components/ui/button'
import type { Usage } from '@/lib/limits'
import { PREFS, readPref, writePref } from '@/lib/prefs'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

/** Only users migrated from before per-user projects have the AI Engineering template (design doc §4.6 item 8). */
const isExistingUser = (usage: Usage | null) => usage?.templates.includes('ai-engineering') ?? false

/** A one-time note to existing users about the new limits and the 45-day rule, which premium doesn't have; dismissed
 * once per browser. */
export function LimitsNotice({ usage }: { usage: Usage | null }) {
  const [dismissed, setDismissed] = useState(() => readPref(PREFS.limitsNotice) === '1')
  if (dismissed || !isExistingUser(usage) || usage?.plan === 'premium') return null
  const dismiss = () => { writePref(PREFS.limitsNotice, '1'); setDismissed(true) }
  return (
    <section aria-labelledby="limits-notice-title"
      className="flex shrink-0 flex-wrap items-start gap-x-6 gap-y-2 border-b border-l-2 border-l-pine bg-paper px-4 py-3 md:px-6">
      <div className="min-w-0 flex-1 basis-80">
        <h2 id="limits-notice-title" className="text-sm font-medium text-ink">What's new</h2>
        <p className="mt-0.5 max-w-3xl text-sm leading-relaxed text-graphite">
          Your projects are now your own copies, with your chats and quiz history. Each account gets 100 messages a month
          (quiz buttons are free) and can start 2 new projects a month. Accounts with no activity for 45 days are deleted,
          after an email warning a week before.
        </p>
      </div>
      <div className="flex shrink-0 items-center gap-1 self-center">
        <Link to="/app/profile" onClick={dismiss}
          className={cn('rounded-lg px-2.5 py-1.5 text-sm font-medium text-pine underline-offset-4 hover:underline', FOCUS)}>
          See your usage</Link>
        <Button variant="outline" size="sm" className="bg-card" onClick={dismiss}>Got it</Button>
      </div>
    </section>
  )
}
