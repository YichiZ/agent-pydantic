import { Brand } from '@/components/brand'
import { Link } from '@/components/link'
import { PATHS } from '@/lib/route'
import { cn } from '@/lib/utils'
import { Container } from './ui'
import { FOCUS } from './styles'

const ANCHORS = [['#how-it-works', 'How it works'], ['#learn', 'Learn'], ['#free-plan', 'Free plan'], ['#faq', 'FAQ']] as const

/** Thin sticky bar with a hairline, and a skip link for keyboard users. */
export function Header() {
  return (
    <header className="sticky top-0 z-40 border-b border-border bg-paper">
      <a
        href="#main"
        className={cn('sr-only focus:not-sr-only focus:absolute focus:top-3 focus:left-4 focus:z-50 focus:rounded-md focus:bg-card focus:px-3 focus:py-2 focus:text-[14.5px] focus:text-ink', FOCUS)}
      >
        Skip to content
      </a>
      <Container className="flex h-16 items-center gap-8">
        <Brand className={FOCUS} />
        <nav aria-label="Sections" className="hidden gap-7 text-[14.5px] text-graphite md:flex">
          {ANCHORS.map(([href, label]) => (
            <a key={href} href={href} className={cn('-mx-2 rounded-md px-2 transition-colors hover:text-ink', FOCUS)}>{label}</a>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-1 sm:gap-2">
          <Link to={PATHS.login} className={cn('rounded-md px-3 py-2 text-[14.5px] font-medium text-ink hover:text-pine', FOCUS)}>
            Log in
          </Link>
          <Link
            to={PATHS.signup}
            className={cn('inline-flex h-9 items-center rounded-[9px] bg-pine px-4 text-[14.5px] font-medium text-paper transition-colors hover:bg-[#184A3B] dark:hover:bg-pine/85', FOCUS)}
          >
            Join the waitlist
          </Link>
        </div>
      </Container>
    </header>
  )
}
