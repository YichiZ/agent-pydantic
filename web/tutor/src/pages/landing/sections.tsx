import { Brand } from '@/components/brand'
import { Link } from '@/components/link'
import { PATHS } from '@/lib/route'
import { cn } from '@/lib/utils'
import { supportAddress } from '@/components/SupportLink'
import { Container, Heading } from './ui'
import { FOCUS } from './styles'

const PAPER = 'https://pubmed.ncbi.nlm.nih.gov/16507066/'
const REVIEW = 'https://www.psychologicalscience.org/news/releases/which-study-strategies-make-the-grade.html'
const INLINE_LINK = cn('rounded-sm underline decoration-border underline-offset-4 transition-colors hover:decoration-ink', FOCUS)

function Bar({ value, label, tone }: { value: number; label: string; tone: 'pine' | 'graphite' }) {
  return (
    <div className="grid grid-cols-[auto_1fr] items-end gap-x-6 gap-y-3 sm:gap-x-8">
      <span className={cn('font-serif text-[clamp(3.5rem,8vw,6rem)] leading-[0.9] font-[420] tracking-[-0.03em] tabular-nums', tone === 'pine' ? 'text-pine' : 'text-graphite')}>
        {value}%
      </span>
      <span className="pb-1 text-[16px] leading-snug text-ink">{label}</span>
      <div className="col-span-2 h-2 rounded-full bg-secondary">
        <div className={cn('h-full rounded-full', tone === 'pine' ? 'bg-pine' : 'bg-graphite/70')} style={{ width: `${value}%` }} />
      </div>
    </div>
  )
}

export function Evidence() {
  return (
    <section id="why-quizzes" aria-labelledby="why-heading" className="scroll-mt-20 border-t border-border py-24 md:py-32">
      <Container className="grid gap-14 md:grid-cols-12 md:gap-12">
        <div className="md:col-span-5">
          <Heading id="why-heading">Rereading feels like learning. Recalling is what sticks.</Heading>
          <p className="mt-6 max-w-[46ch] text-[17px] leading-[1.6] text-graphite">
            Students who read a passage once and then recalled it three times remembered far more a week later than
            students who read it four times. In a companion experiment, rereaders scored slightly higher five minutes
            later; a week later the order flipped. Pulling an answer out of memory is harder work, and that effort is
            what keeps it there.
          </p>
          <p className="mt-6 max-w-[46ch] text-[17px] leading-[1.6] text-graphite">
            A 2013 review of ten common study techniques rated practice testing one of only two of high utility, and
            rereading and highlighting low.{' '}
            <a href={REVIEW} target="_blank" rel="noreferrer" className={INLINE_LINK}>Dunlosky et al., 2013</a>
          </p>
        </div>
        <figure className="md:col-span-6 md:col-start-7 md:pt-2">
          <p className="mb-8 text-[15px] text-graphite">Share of a passage remembered one week after studying it</p>
          <div className="space-y-10">
            <Bar value={61} label="Read once, recalled 3 times" tone="pine" />
            <Bar value={40} label="Read 4 times" tone="graphite" />
          </div>
          <figcaption className="mt-10 border-t border-border pt-4 text-[14px] leading-[1.6] text-graphite">
            Roediger &amp; Karpicke (2006), “Test-enhanced learning”, <i>Psychological Science</i>, Experiment 2.{' '}
            <a href={PAPER} target="_blank" rel="noreferrer" className={INLINE_LINK}>Read the paper</a>
          </figcaption>
        </figure>
      </Container>
    </section>
  )
}

const LIMITS = [
  ['100 messages a month', 'Across Chats and Learn. The I don’t know, Hint and End quiz buttons don’t count.'],
  ['2 new projects a month', 'Re-adding the Agentic System Design starter doesn’t count.'],
  ['25 MB knowledge base', 'The indexed text of the PDFs and links you add. The starter course doesn’t count.'],
  ['25 MB of files', 'Your uploaded PDFs and saved copies of your links.'],
] as const

export function FreePlan() {
  return (
    <section id="free-plan" aria-labelledby="plan-heading" className="scroll-mt-20 border-t border-border py-24 md:py-32">
      <Container className="grid gap-10 md:grid-cols-12 md:gap-12">
        <div className="md:col-span-4">
          <Heading id="plan-heading">Free to use</Heading>
          <p className="mt-6 max-w-[40ch] text-[17px] leading-[1.6] text-graphite">
            The free plan has four limits. Monthly counts reset on the 1st (UTC), and Profile shows how much you have left.
          </p>
        </div>
        <div className="md:col-span-7 md:col-start-6">
          <dl className="grid lg:grid-cols-2">
            {LIMITS.map(([limit, note]) => (
              <div key={limit} className="border-t border-border py-6 lg:pr-8">
                <dt className="font-serif text-[22px] leading-[1.3] font-[450] tracking-[-0.01em] text-ink">{limit}</dt>
                <dd className="mt-2 max-w-[40ch] text-[16px] leading-[1.6] text-graphite">{note}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-4 border-t border-border pt-6 text-[16px] leading-[1.6] text-graphite">
            An account with no activity for 45 days is deleted, with everything in it. You get an email a week before.
            You can also delete your account yourself, any time, in Settings.
          </p>
        </div>
      </Container>
    </section>
  )
}

const FAQ = [
  ['What can I add to a project?', 'PDFs and web links. Each one is split into sections and indexed in the background, so you can keep chatting while it runs. Every section and page can be cited.'],
  ['How do I get an account?', 'Join the waitlist with your email. We let people in gradually, and your invite arrives as a link to choose a password.'],
  ['Does a new account start empty?', 'No. Your first project is the Agentic System Design course from Hello Interview, with prompts to get you started. Each lesson links to its page on the course site.'],
  ['How are quizzes graded?', 'Each answer gets 0 (missed), 1 (partial) or 2 (got it), with a note on what you got right and what you missed, cited to the section to reread. Later quizzes lean toward what you keep missing.'],
  ['How is Learn different from a quiz?', 'A quiz asks you questions on a chapter, a source or the whole project. Learn takes one chapter and teaches it by asking, keeps a skill map as you go, and ends with a final assessment. It’s in beta.'],
  ['What happens when the sources don’t cover my question?', 'It tells you before anything else. If it adds what it knows from outside the sources, that part is labeled, so you never mistake it for something the book says.'],
  ['Who can see my projects?', 'Only you. Your projects, files, chats and grades aren’t shared with other users.'],
  ['Is it a replacement for reading?', 'No. Every answer points back to a page, and every missed question tells you where to look. It’s there to send you back to the book with a reason.'],
] as const

export function Faq() {
  return (
    <section id="faq" aria-labelledby="faq-heading" className="scroll-mt-20 border-t border-border pt-24 pb-24 md:pt-32 md:pb-32">
      <Container className="grid gap-10 md:grid-cols-12 md:gap-12">
        <Heading id="faq-heading" className="md:col-span-4">Questions</Heading>
        <div className="md:col-span-7 md:col-start-6">
          {FAQ.map(([q, a]) => (
            <details key={q} className="ld-faq group border-b border-border first:border-t">
              <summary className={cn('flex cursor-pointer items-center justify-between gap-6 rounded-sm py-5 text-[17px] font-medium text-ink transition-colors hover:text-pine', FOCUS)}>
                {q}
                <span aria-hidden="true" className="ld-plus text-graphite group-hover:text-pine" />
              </summary>
              <p className="max-w-[62ch] pb-6 text-[17px] leading-[1.6] text-graphite">{a}</p>
            </details>
          ))}
        </div>
      </Container>
    </section>
  )
}

export function FinalCta() {
  return (
    <section aria-labelledby="cta-heading" className="bg-panel py-24 text-panel-foreground md:py-32">
      <Container className="flex flex-col items-start gap-10 md:flex-row md:items-end md:justify-between">
        <h2 id="cta-heading" className="max-w-[16ch] font-serif text-[clamp(2.25rem,5vw,4rem)] leading-[1.04] font-[450] tracking-[-0.024em] text-balance">
          Open the book. Then prove you read it.
        </h2>
        <div className="flex flex-col items-start gap-4">
          <Link
            to={PATHS.signup}
            className={cn(
              'inline-flex h-12 items-center rounded-[10px] bg-panel-foreground px-6 text-[15px] font-medium text-panel transition-colors hover:bg-white',
              'outline-none focus-visible:ring-2 focus-visible:ring-panel-foreground focus-visible:ring-offset-2 focus-visible:ring-offset-panel',
            )}
          >
            Join the waitlist
          </Link>
          <p className="text-[15px] text-panel-foreground/70">
            Already have an account?{' '}
            <Link to={PATHS.login} className="rounded-sm text-panel-foreground underline underline-offset-4 decoration-panel-foreground/40 hover:decoration-panel-foreground outline-none focus-visible:ring-2 focus-visible:ring-panel-foreground focus-visible:ring-offset-2 focus-visible:ring-offset-panel">
              Log in
            </Link>
          </p>
        </div>
      </Container>
    </section>
  )
}

const YEAR = new Date().getFullYear()

export function Footer() {
  return (
    <footer className="py-10">
      <Container className="flex flex-wrap items-center justify-between gap-6 text-[14px] text-graphite">
        <div className="flex items-center gap-4">
          <Brand className={FOCUS} />
          <span>© {YEAR} Tutor</span>
        </div>
        <nav aria-label="Account" className="flex gap-5">
          {supportAddress() && <a href={`mailto:${supportAddress()}`} className={cn('rounded-sm hover:text-ink', FOCUS)}>Contact the founder</a>}
          <Link to={PATHS.login} className={cn('rounded-sm hover:text-ink', FOCUS)}>Log in</Link>
          <Link to={PATHS.signup} className={cn('rounded-sm hover:text-ink', FOCUS)}>Join the waitlist</Link>
        </nav>
      </Container>
    </footer>
  )
}
