import { Button } from '@/components/ui/button'
import { Page } from '@/components/shell/Page'
import { SupportLink } from '@/components/SupportLink'
import { INACTIVE_RULE } from '@/components/DeleteAccount'
import {
  filesLeft, kbLeft, left, messagesLeft, projectsLeft, resetDate, type Allowance, type Usage,
} from '@/lib/limits'

type Props = { email: string; usage: Usage | null; usageError: string; onSignOut: () => void; signOutError: string }

/** Profile (§3.2.3, §4.5.1 rule 5): email, plan, the four limits counting what's left, sign out. */
export function Profile({ email, usage, usageError, onSignOut, signOutError }: Props) {
  const rows: [string, Allowance, string][] = usage ? [
    ['Messages', usage.messages, messagesLeft(usage.messages)],
    ['New projects', usage.projects, projectsLeft(usage.projects)],
    ['Knowledge base', usage.kb_bytes, kbLeft(usage.kb_bytes)],
    ['File storage', usage.file_bytes, filesLeft(usage.file_bytes)],
  ] : []
  const plan = usage?.plan || 'free'
  return (
    <Page title="Profile">
      <dl className="grid grid-cols-[7rem_minmax(0,1fr)] gap-y-2 text-sm">
        <dt className="text-graphite">Email</dt><dd className="truncate text-ink">{email}</dd>
        <dt className="text-graphite">Plan</dt><dd className="text-ink">{plan[0].toUpperCase() + plan.slice(1)}</dd>
      </dl>
      {plan !== 'premium' && <p className="mt-3 max-w-prose text-sm text-graphite">{INACTIVE_RULE}</p>}

      <section aria-labelledby="usage" className="mt-10">
        <h2 id="usage" className="font-serif text-xl font-medium text-ink">Usage</h2>
        {usageError && <p role="alert" className="mt-3 text-sm text-destructive">Usage didn't load: {usageError}</p>}
        {!usage && !usageError && <p className="mt-3 text-sm text-graphite">Loading…</p>}
        <ul className="mt-4 divide-y divide-border border-y border-border">
          {rows.map(([label, a, line]) => (
            <li key={label} className="grid gap-x-6 gap-y-1.5 py-4 sm:grid-cols-[9rem_minmax(0,1fr)_auto] sm:items-center">
              <span className="text-sm font-medium text-ink">{label}</span>
              <span className="flex flex-col gap-2">
                <span className="text-sm text-ink tabular-nums">{line}</span>
                <span aria-hidden="true" className="h-1 w-full max-w-64 overflow-hidden rounded-full bg-ink/[0.07]">
                  <span className="block h-full rounded-full bg-pine" style={{ width: `${a.max === null ? 100 : a.max ? (left(a) / a.max) * 100 : 0}%` }} />
                </span>
              </span>
              <span className="text-xs text-graphite sm:text-right">
                {a.max !== null && (a.resets_on ? `Resets ${resetDate(a.resets_on)}` : 'Frees up when you remove a source')}
              </span>
            </li>
          ))}
        </ul>
      </section>

      <div className="mt-10 flex flex-wrap items-center gap-x-5 gap-y-3">
        <Button variant="outline" onClick={onSignOut}>Sign out</Button>
        <SupportLink subject="Tutor: hello" email={email} />
      </div>
      {signOutError && <p role="alert" className="mt-3 text-sm text-destructive">{signOutError}</p>}
    </Page>
  )
}
