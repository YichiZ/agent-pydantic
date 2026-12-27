import { Link } from '@/components/link'
import { PATHS } from '@/lib/route'
import { Header } from './landing/Header'
import { HeroDemo } from './landing/HeroDemo'
import { HowItWorks } from './landing/HowItWorks'
import { Learn } from './landing/Learn'
import { Posts } from './landing/Posts'
import { Tour } from './landing/Tour'
import { Evidence, Faq, FinalCta, Footer, FreePlan } from './landing/sections'
import { Container } from './landing/ui'
import { CTA, QUIET } from './landing/styles'
import './landing/landing.css'

function Hero() {
  return (
    <section aria-labelledby="hero-heading" className="pt-14 pb-24 md:pt-24 md:pb-32">
      <Container className="grid items-center gap-14 lg:grid-cols-12 lg:gap-12">
        <div className="lg:col-span-5">
          <h1
            id="hero-heading"
            className="font-serif text-[clamp(2.75rem,6.2vw,5rem)] leading-[1.02] font-[450] tracking-[-0.025em] text-ink text-balance"
          >
            A tutor that has read every page.
          </h1>
          <p className="mt-6 max-w-[44ch] text-[17px] leading-[1.6] text-graphite sm:text-[18px]">
            Put your PDFs and web links in a project and ask about them. Every answer cites the section it came from.
            Then get quizzed one question at a time, or learn a chapter until you can teach it back.
          </p>
          <div className="mt-9 flex flex-wrap items-center gap-2">
            <Link to={PATHS.signup} className={CTA}>Join the waitlist</Link>
            <Link to={PATHS.login} className={QUIET}>Log in</Link>
          </div>
          <p className="mt-5 text-[14.5px] text-graphite">Free, by invitation. Your first project comes with the Agentic System Design course.</p>
        </div>
        <div className="lg:col-span-7 lg:pl-4">
          <HeroDemo />
        </div>
      </Container>
    </section>
  )
}

/** The public front page: what Tutor does, Learn, why quizzing works, the free plan, and the way in. */
export function Landing() {
  return (
    <div className="min-h-svh overflow-x-clip bg-paper font-sans text-ink">
      <Header />
      <main id="main">
        <Hero />
        <HowItWorks />
        <Posts />
        <Learn />
        <Tour />
        <Evidence />
        <FreePlan />
        <Faq />
        <FinalCta />
      </main>
      <Footer />
    </div>
  )
}
