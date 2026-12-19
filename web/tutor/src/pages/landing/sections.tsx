import { Brand } from '@/components/brand'
import { Link } from '@/components/link'
import { PATHS } from '@/lib/route'
import { cn } from '@/lib/utils'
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
    <section id="why-quizzes" aria-labelledby="why-heading" className="scroll-mt-20 border-y border-border bg-card py-24 md:py-32">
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

const WONT = [
  ['It won’t answer from outside the sources without telling you.', 'If the project’s sources don’t cover a question, it says so first, and labels anything it adds from elsewhere. When two sources disagree, you see both, each cited.'],
  ['It won’t show your chats or grades to other users.', 'Each person’s chats and quiz grades are their own. Other users can’t see them.'],
  ['It won’t hand you trivia.', 'Questions ask you to explain, compare, say why or say when. The kind of thing an interviewer follows up on.'],
] as const

export function WontDo() {
  return (
    <section aria-labelledby="wont-heading" className="py-10 md:py-12">
      <Container className="grid gap-10 md:grid-cols-12 md:gap-12">
        <Heading id="wont-heading" className="md:col-span-4">What it won’t do</Heading>
        <ul className="md:col-span-7 md:col-start-6">
          {WONT.map(([lead, body]) => (
            <li key={lead} className="border-t border-border py-7 first:border-t-0 first:pt-1 md:first:pt-2">
              <p className="font-serif text-[22px] leading-[1.3] font-[450] tracking-[-0.01em] text-ink">{lead}</p>
              <p className="mt-2 max-w-[58ch] text-[17px] leading-[1.6] text-graphite">{body}</p>
            </li>
          ))}
        </ul>
      </Container>
    </section>
  )
}

const FAQ = [
  ['What sources can a project have?', 'The owner adds PDF books and saved web courses to a project; every section and page can be cited.'],
  ['How are quizzes graded?', 'Each answer gets 0 (missed), 1 (partial) or 2 (got it), with a note on what you got right and what you missed, cited to the section to reread. The grade is saved, so later quizzes lean toward what you keep missing.'],
  ['Can I quiz just one chapter?', 'Yes. Say “quiz me on chapter 4”, name a source, or name a topic. “Quiz me” on its own draws from the whole project.'],
  ['Who sees my chats?', 'Your chats and grades are hidden from other users. You can keep several chats per project and come back to any of them.'],
  ['What happens when the sources don’t cover my question?', 'It tells you before anything else. If it adds what it knows from outside the sources, that part is labeled, so you never mistake it for something the book says.'],
  ['Is it a replacement for reading?', 'No. Every answer points back to a page, and every missed question tells you where to look. It’s there to send you back to the book with a reason.'],
] as const

export function Faq() {
  return (
    <section id="faq" aria-labelledby="faq-heading" className="scroll-mt-20 pt-10 pb-24 md:pt-12 md:pb-32">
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
    <section aria-labelledby="cta-heading" className="bg-ink py-24 text-paper md:py-32">
      <Container className="flex flex-col items-start gap-10 md:flex-row md:items-end md:justify-between">
        <h2 id="cta-heading" className="max-w-[16ch] font-serif text-[clamp(2.25rem,5vw,4rem)] leading-[1.04] font-[450] tracking-[-0.024em] text-balance">
          Open the book. Then prove you read it.
        </h2>
        <div className="flex flex-col items-start gap-4">
          <Link
            to={PATHS.signup}
            className={cn(
              'inline-flex h-12 items-center rounded-[10px] bg-paper px-6 text-[15px] font-medium text-ink transition-colors hover:bg-white',
              'outline-none focus-visible:ring-2 focus-visible:ring-paper focus-visible:ring-offset-2 focus-visible:ring-offset-ink',
            )}
          >
            Create your account
          </Link>
          <p className="text-[15px] text-paper/70">
            Already have an account?{' '}
            <Link to={PATHS.login} className="rounded-sm text-paper underline underline-offset-4 decoration-paper/40 hover:decoration-paper outline-none focus-visible:ring-2 focus-visible:ring-paper focus-visible:ring-offset-2 focus-visible:ring-offset-ink">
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
          <Link to={PATHS.login} className={cn('rounded-sm hover:text-ink', FOCUS)}>Log in</Link>
          <Link to={PATHS.signup} className={cn('rounded-sm hover:text-ink', FOCUS)}>Sign up</Link>
        </nav>
      </Container>
    </footer>
  )
}
