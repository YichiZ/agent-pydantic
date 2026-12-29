import { Button } from '@/components/ui/button'
import { Page, SectionTitle } from '@/components/shell/Page'
import { AllowanceBar } from '@/components/AllowanceBar'
import { SupportLink } from '@/components/SupportLink'
import { INACTIVE_RULE } from '@/components/DeleteAccount'
import {
  filesLeft, kbLeft, messagesLeft, projectsLeft, resetDate, type Allowance, type Usage,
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
      <dl className="grid grid-cols-[4rem_minmax(0,1fr)] gap-y-2 text-sm">
        <dt className="text-graphite">Email</dt><dd className="truncate text-ink">{email}</dd>
        <dt className="text-graphite">Plan</dt><dd className="text-ink">{plan[0].toUpperCase() + plan.slice(1)}</dd>
      </dl>
      {plan !== 'premium' && <p className="mt-3 max-w-prose text-sm text-graphite">{INACTIVE_RULE}</p>}

      <section aria-labelledby="usage" className="@container mt-10">
        <SectionTitle id="usage">Usage</SectionTitle>
        {usageError && <p role="alert" className="mt-3 text-sm text-destructive">Usage didn't load: {usageError}</p>}
        {!usage && !usageError && <p className="mt-3 text-sm text-graphite">Loading…</p>}
        <ul className="mt-4 divide-y divide-border/70 border-y border-border/70">
          {rows.map(([label, a, line]) => (
            <li key={label} className="grid gap-x-8 gap-y-2 py-4 text-sm @lg:grid-cols-[13rem_minmax(0,1fr)]">
              <div className="flex items-baseline justify-between gap-x-4 @lg:flex-col @lg:gap-y-0.5">
                <span className="font-medium text-ink">{label}</span>
                {a.max !== null && <span className="text-xs text-graphite">
                  {a.resets_on ? `Resets ${resetDate(a.resets_on)}` : 'Frees up when you remove a source'}</span>}
              </div>
              <div className="flex flex-col gap-2 text-ink tabular-nums">{line}<AllowanceBar allowance={a} /></div>
            </li>
          ))}
        </ul>
      </section>

      <div className="mt-10 flex flex-wrap items-center gap-x-5 gap-y-3">
        <Button variant="outline" className="pointer-coarse:h-10" onClick={onSignOut}>Sign out</Button>
        <SupportLink subject="Tutor: hello" email={email} />
      </div>
      {signOutError && <p role="alert" className="mt-3 text-sm text-destructive">{signOutError}</p>}
    </Page>
  )
}
