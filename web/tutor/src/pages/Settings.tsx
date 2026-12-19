import { Switch } from 'radix-ui'
import { Button } from '@/components/ui/button'
import { Page } from '@/components/shell/Page'
import { DOCK_DEFAULT, type DockPrefs } from '@/components/shell/DockedChat'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

/** Settings (§3.2.3): docked chat preferences. Delete my account comes in step 7. */
export function Settings({ dock }: { dock: DockPrefs }) {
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
                'data-[state=checked]:translate-x-[18px]')} />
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
    </Page>
  )
}
