import type { ReactNode } from 'react'
import { ArrowDown } from 'lucide-react'
import type { Example } from '@/lib/example'

/** A worked example drawn as a flow: who acts, what happens, then what it shows. `md` draws inline markdown. */
export function WorkedExample({ example: { title, situation, steps, takeaway }, md }: {
  example: Example; md: (text: string) => ReactNode
}) {
  return (
    <figure aria-label={`Worked example${title && `: ${title}`}`} className="my-3 rounded-xl border border-pine/25 bg-pine/[0.04] p-4">
      <figcaption>
        <span className="block font-sans text-[13px] font-medium text-pine">Worked example</span>
        {title && <span className="mt-0.5 block text-[1.1em] font-medium text-ink">{title}</span>}
      </figcaption>
      {situation && <div className="mt-1.5 text-graphite">{md(situation)}</div>}
      <div role="list" className="mt-3">
        {steps.map((s, i) => (
          <div role="listitem" key={i}>
            {i > 0 && <ArrowDown aria-hidden="true" className="mx-auto my-1 size-4 text-pine/60" />}
            <div className="rounded-lg border border-border bg-card px-3 py-2 [&>p]:mt-0">
              {s.who && <span className="block font-sans text-[13px] font-medium text-pine">{s.who}</span>}
              {md(s.what)}
            </div>
          </div>
        ))}
      </div>
      {takeaway && <div className="mt-3 border-l-2 border-pine pl-3 text-ink">{md(takeaway)}</div>}
    </figure>
  )
}
