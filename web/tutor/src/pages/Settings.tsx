import { Switch } from 'radix-ui'
import { Button } from '@/components/ui/button'
import { Page } from '@/components/shell/Page'
import { DOCK_DEFAULT, type DockPrefs } from '@/components/shell/DockedChat'
import { DeleteAccount, INACTIVE_RULE } from '@/components/DeleteAccount'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'
import type { SupabaseClient } from '@supabase/supabase-js'

type Props = { dock: DockPrefs; sb: SupabaseClient; email: string; plan?: string; onSignOut: () => void }

/** Settings (§3.2.3): docked chat preferences; the account section last, with the 45-day rule and Delete my account. */
export function Settings({ dock, sb, email, plan, onSignOut }: Props) {
  return (
    <Page title="Settings">
      <section aria-labelledby="dock-settings">
        <h2 id="dock-settings" className="text-sm font-medium text-ink">Docked chat</h2>
        <p className="mt-1 text-sm text-graphite">The chat beside Knowledge Base, Plan, Settings and Profile.</p>
        <div className="mt-4 divide-y divide-border border-y border-border">
          <div className="flex items-center justify-between gap-6 py-4">
            <label htmlFor="start-minimized" className="text-sm">
              <span className="block text-ink">Open minimized</span>
              <span className="mt-0.5 block text-graphite">Start each visit with the chat as a small pill in the corner.</span>
            </label>
            <Switch.Root id="start-minimized" checked={dock.startMinimized} onCheckedChange={dock.setStartMinimized}
              className={cn('relative h-6 w-10 shrink-0 rounded-full bg-input/70 transition-colors data-[state=checked]:bg-pine', FOCUS)}>
              <Switch.Thumb className={cn('block size-5 translate-x-0.5 rounded-full bg-white shadow-sm transition-transform',
                'data-[state=checked]:translate-x-[18px] dark:data-[state=checked]:bg-paper')} />
            </Switch.Root>
          </div>
          <div className="flex items-center justify-between gap-6 py-4">
            <p className="text-sm">
              <span className="block text-ink">Width</span>
              <span className="mt-0.5 block text-graphite tabular-nums">
                {dock.width} px. Drag the chat's left edge to change it.</span>
            </p>
            <Button variant="outline" disabled={dock.width === DOCK_DEFAULT} onClick={() => dock.setWidth(DOCK_DEFAULT)}>
              Reset width</Button>
          </div>
        </div>
      </section>

      <section aria-labelledby="account-settings" className="mt-12">
        <h2 id="account-settings" className="text-sm font-medium text-ink">Account</h2>
        {plan !== 'premium' && <p className="mt-1 text-sm text-graphite">{INACTIVE_RULE}</p>}
        <div className="mt-4 flex flex-col gap-4 border-y border-destructive/25 py-4 sm:flex-row sm:items-center sm:justify-between sm:gap-6">
          <p className="text-sm">
            <span className="block text-ink">Delete my account</span>
            <span className="mt-0.5 block text-graphite">
              Deletes your projects, chats, quiz history and uploaded files. This can't be undone.</span>
          </p>
          <DeleteAccount sb={sb} email={email} onSignOut={onSignOut} />
        </div>
      </section>
    </Page>
  )
}
