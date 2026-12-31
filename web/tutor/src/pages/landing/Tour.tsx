import { useState } from 'react'
import { useDark } from '@/lib/theme'
import { cn } from '@/lib/utils'
import { Container, Heading } from './ui'
import { FOCUS } from './styles'

// Real screenshots of the signed-in app in both themes, taken from the e2e fake (e2e/screenshots.spec.ts).
const PAGES = [
  { id: 'chat', name: 'Chats', body: 'The chats in your project, listed by day. Answers carry citation chips, and follow-up chips sit under each reply.',
    alt: 'The Chats page: a chat whose answer has two citation chips, with three follow-up chips under it.' },
  { id: 'learn', name: 'Learn', body: 'Every chapter in the project with its progress, and the skill map of the one you’re working on.',
    alt: 'The Learn page: a session on LLM Fundamentals with its skill map, a question, and I don’t know, Hint and Just tell me.' },
  { id: 'kb', name: 'Knowledge Base', body: 'The starter lessons and everything you add, with how much of your 25 MB is left. A chat stays docked beside it.',
    alt: 'The Knowledge Base page: starter lessons marked Ready with their passages, and an Add Sources button.' },
  { id: 'profile', name: 'Profile', body: 'What’s left of each free-plan limit this month, and when it resets.',
    alt: 'The Profile page: messages, new projects, knowledge base and file storage, each with what is left.' },
] as const
type PageId = (typeof PAGES)[number]['id']

/** A look at the real app, one page at a time. */
export function Tour() {
  const [active, setActive] = useState<PageId>('chat')
  const theme = useDark() ? '-dark' : ''
  const page = PAGES.find((p) => p.id === active)!
  return (
    <section id="inside" aria-labelledby="tour-heading" className="scroll-mt-20 py-24 md:py-32">
      <Container>
        <Heading id="tour-heading" className="max-w-[22ch]">Everything in one sidebar.</Heading>
        <div role="group" aria-label="App pages" className="mt-10 flex flex-wrap gap-2">
          {PAGES.map((p) => (
            <button key={p.id} type="button" aria-pressed={p.id === active} onClick={() => setActive(p.id)}
              className={cn('h-9 rounded-full border px-4 text-[14.5px] transition-colors', FOCUS,
                p.id === active ? 'border-pine bg-pine text-paper' : 'border-border bg-card text-ink hover:border-pine/40')}>
              {p.name}
            </button>
          ))}
        </div>
        <p aria-live="polite" className="mt-5 max-w-[62ch] text-[17px] leading-[1.6] text-graphite">{page.body}</p>
        <figure className="mx-auto mt-8 max-w-[400px] overflow-hidden md:max-w-none rounded-[14px] border border-border bg-card shadow-[0_1px_1px_rgb(24_34_43/0.04),0_24px_48px_-20px_rgb(24_34_43/0.18)]">
          {/* All four load lazily and stay mounted, so switching never waits on the network. */}
          <div className="grid">
            {PAGES.map((p) => (
              // A phone gets the page as it looks on a phone; the desktop shot would be unreadable there.
              <picture key={p.id} aria-hidden={p.id !== active || undefined}
                className={cn('col-start-1 row-start-1', p.id !== active && 'invisible')}>
                <source media="(max-width: 767px)" srcSet={`/tour/${p.id}-phone${theme}.webp`} width={780} height={1688} />
                <img src={`/tour/${p.id}${theme}.webp`} alt={p.alt} width={1280} height={800} loading="lazy" decoding="async"
                  className="h-auto w-full" />
              </picture>
            ))}
          </div>
        </figure>
      </Container>
    </section>
  )
}
