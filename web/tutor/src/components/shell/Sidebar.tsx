import type { ReactNode } from 'react'
import {
  GraduationCap, LibraryBig, Mail, MessagesSquare, PanelLeftClose, PanelLeftOpen, Route as RouteIcon, Settings2,
} from 'lucide-react'
import { BrandMark } from '@/components/brand'
import { Link } from '@/components/link'
import { supportAddress, supportHref } from '@/components/SupportLink'
import { chatPath, type AppPage } from '@/lib/route'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

type Props = {
  page: AppPage
  /** The active thread, so Chats opens on the same thread the docked chat shows. */
  chatId: string | null
  email: string
  /** The icon rail (~56 px): labels hide, each item keeps its name for screen readers and as a tooltip. */
  rail: boolean
  /** Hidden in the phone drawer, which is always full width. */
  onToggleRail?: () => void
  /** A link was followed (closes the phone drawer). */
  onNavigate?: () => void
  switcher: ReactNode
}

const ITEM = cn('group/item relative flex h-9 items-center gap-3 rounded-lg px-2.5 text-sm text-graphite transition-colors',
  'hover:bg-ink/[0.045] hover:text-ink [&>svg]:size-[18px] [&>svg]:shrink-0', FOCUS)
const ACTIVE = 'bg-pine/[0.08] font-medium text-ink hover:bg-pine/[0.08] [&>svg]:text-pine'

function Soon({ rail }: { rail: boolean }) {
  if (rail) return null
  return <span className="ml-auto rounded-full border border-border px-1.5 py-px text-[10.5px] leading-4 font-normal text-graphite">
    Coming soon</span>
}

/** The left sidebar (design doc §3.2.3): brand, project switcher, nav, and the footer. */
export function Sidebar({ page, chatId, email, rail, onToggleRail, onNavigate, switcher }: Props) {
  const nav = (to: string, here: boolean, icon: ReactNode, label: string, soon = false) => (
    <Link to={to} onClick={onNavigate} aria-current={here ? 'page' : undefined} title={rail ? label : undefined}
      aria-label={rail ? (soon ? `${label} (coming soon)` : label) : undefined}
      className={cn(ITEM, here && ACTIVE, rail && 'justify-center px-0')}>
      {icon}{!rail && <span className="truncate">{label}</span>}{soon && <Soon rail={rail} />}
    </Link>
  )
  return (
    <div className={cn('flex h-full flex-col gap-5 bg-paper py-3', rail ? 'px-2' : 'px-3')}>
      <div className={cn('flex h-9 items-center', rail ? 'justify-center' : 'justify-between pl-1.5')}>
        {!rail && (
          <Link to="/app" onClick={onNavigate} className={cn('inline-flex items-center gap-2 rounded-md text-ink', FOCUS)}>
            <BrandMark />
            <span className="font-serif text-[1.35rem] leading-none font-medium tracking-[-0.01em]">Tutor</span>
          </Link>
        )}
        {onToggleRail && (
          <button type="button" onClick={onToggleRail} aria-label={rail ? 'Expand sidebar' : 'Collapse sidebar'}
            title={rail ? 'Expand sidebar' : 'Collapse sidebar'} aria-expanded={!rail}
            className={cn('grid size-8 place-items-center rounded-lg text-graphite hover:bg-ink/[0.045] hover:text-ink', FOCUS)}>
            {rail ? <PanelLeftOpen className="size-[18px]" /> : <PanelLeftClose className="size-[18px]" />}
          </button>
        )}
      </div>

      {switcher}

      <nav aria-label="Main" className="flex flex-col gap-0.5">
        {nav(chatPath(chatId), page === 'chats', <MessagesSquare />, 'Chats')}
        <span aria-disabled="true" title={rail ? 'Learn (coming soon)' : undefined}
          aria-label={rail ? 'Learn (coming soon)' : undefined}
          className={cn(ITEM, 'cursor-default text-graphite/70 hover:bg-transparent hover:text-graphite/70', rail && 'justify-center px-0')}>
          <GraduationCap />{!rail && <span>Learn</span>}<Soon rail={rail} />
        </span>
        {nav('/app/kb', page === 'kb', <LibraryBig />, 'Knowledge Base')}
        {nav('/app/plan', page === 'plan', <RouteIcon />, 'Plan', true)}
      </nav>

      <div className="mt-auto flex flex-col gap-0.5 border-t border-border/80 pt-3">
        {nav('/app/settings', page === 'settings', <Settings2 />, 'Settings')}
        {supportAddress() && (
          <a href={supportHref('Tutor: hello', email)} title={rail ? 'Contact the founder' : undefined}
            aria-label={rail ? 'Contact the founder' : undefined} className={cn(ITEM, rail && 'justify-center px-0')}>
            <Mail />{!rail && <span className="truncate">Contact the founder</span>}
          </a>
        )}
        <Link to="/app/profile" onClick={onNavigate} aria-current={page === 'profile' ? 'page' : undefined}
          title={rail ? `Profile (${email})` : undefined} aria-label={rail ? 'Profile' : undefined}
          className={cn(ITEM, 'h-auto py-1.5', page === 'profile' && ACTIVE, rail && 'justify-center px-0')}>
          <span aria-hidden="true"
            className="grid size-[22px] shrink-0 place-items-center rounded-full bg-pine text-[11px] font-medium text-paper">
            {email.charAt(0).toUpperCase() || '?'}
          </span>
          {!rail && (
            <span className="flex min-w-0 flex-col leading-tight">
              <span>Profile</span>
              <span className="truncate text-xs font-normal text-graphite">{email}</span>
            </span>
          )}
        </Link>
      </div>
    </div>
  )
}
