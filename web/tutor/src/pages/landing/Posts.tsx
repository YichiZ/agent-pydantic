import { ArrowUpRight } from 'lucide-react'
import { cn } from '@/lib/utils'
import { FOCUS } from './styles'
import { Container, Heading } from './ui'

const POSTS = [
  { author: 'Anthropic', title: 'Effective harnesses for long-running agents', url: 'https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents',
    about: 'How to keep a coding agent making progress when the work outlasts one context window.' },
  { author: 'Hamel Husain', title: 'AI Evals: Everything You Need to Know', url: 'https://hamel.dev/blog/posts/evals-faq/',
    about: 'Straight answers on error analysis, traces and how much evaluation is enough.' },
  { author: 'Eugene Yan', title: 'Patterns for Building LLM-based Systems & Products', url: 'https://eugeneyan.com/writing/llm-patterns/',
    about: 'Seven patterns, from evals and retrieval to guardrails, and when each one helps.' },
  { author: 'Lilian Weng', title: 'LLM Powered Autonomous Agents', url: 'https://lilianweng.github.io/posts/2023-06-23-agent/',
    about: 'How planning, memory and tool use fit together in an agent.' },
] as const

/** Posts worth studying, linked to their authors' own pages: examples of what to paste into a project. */
export function Posts() {
  return (
    <section id="posts" aria-labelledby="posts-heading" className="scroll-mt-20 py-24 md:py-32">
      <Container className="grid gap-10 md:grid-cols-12 md:gap-12">
        <div className="md:col-span-4">
          <Heading id="posts-heading">Finally study the posts you bookmarked.</Heading>
          <p className="mt-6 max-w-[40ch] text-[17px] leading-[1.6] text-graphite">
            Paste a post’s link into a project, then ask about it or get quizzed on it. Here are four good ones to start with.
          </p>
        </div>
        <ul className="border-b border-border md:col-span-7 md:col-start-6">
          {POSTS.map((p) => (
            <li key={p.url} className="border-t border-border">
              <a href={p.url} target="_blank" rel="noreferrer" className={cn('group flex items-start gap-6 rounded-sm py-6', FOCUS)}>
                <span className="min-w-0 flex-1">
                  <span className="block text-[14.5px] text-graphite">{p.author}</span>
                  <span className="mt-1 block font-serif text-[22px] leading-[1.3] font-[450] tracking-[-0.01em] text-ink transition-colors group-hover:text-pine">{p.title}</span>
                  <span className="mt-2 block max-w-[52ch] text-[16px] leading-[1.6] text-graphite">{p.about}</span>
                </span>
                <ArrowUpRight aria-hidden="true" className="mt-1 size-5 shrink-0 text-graphite transition-colors group-hover:text-pine" />
                <span className="sr-only">(new tab)</span>
              </a>
            </li>
          ))}
        </ul>
      </Container>
    </section>
  )
}
