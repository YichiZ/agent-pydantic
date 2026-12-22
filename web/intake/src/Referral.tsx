import { useState } from 'react'
import type { JobDetail } from './api.ts'
import { FaxPane } from './FaxPane.tsx'
import { labelOf, nameOf, outcomeOf, receivedAt, sourceOf } from './labels.ts'
import { Summary } from './Summary.tsx'

const WAITING: Partial<Record<JobDetail['status'], string>> = {
  pending: 'This referral is waiting to be read. Refresh to check again.',
  in_progress: 'This referral is being read now. Refresh to check again.',
  cancelled: 'Reading this referral was cancelled, so there is no outcome.',
  failed: 'This referral could not be read, so there is no outcome. Handle it by hand.',
  completed: 'This referral has no summary.',
}

const capitalized = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

/** Mount with the job's id and start time as key: the page and quote on screen belong to one run of one referral. */
export function Referral({ job }: { job: JobDetail }) {
  const [page, setPage] = useState(job.pages[0]?.page ?? 1)
  // A new object on every click, so clicking the same quote again scrolls back to it.
  const [active, setActive] = useState<{ index: number } | null>(null)

  const cite = (index: number) => {
    const cited = job.citations[index].page
    if (job.pages.some((candidate) => candidate.page === cited)) setPage(cited)
    setActive({ index })
  }
  const from = job.sender.fax ?? job.sender.email
  const outcome = outcomeOf(job)

  return (
    <article className="referral">
      <header className="heading">
        <h2>{nameOf(job)}</h2>
        <p className="meta">
          {sourceOf(job)}
          {from && ` from ${from}`}
          {job.recipient && ` to ${job.recipient}`}, received {receivedAt(job.received_at)}
        </p>
      </header>
      <FaxPane
        pages={job.pages}
        citations={job.citations}
        page={page}
        active={active}
        onPage={(next) => {
          setPage(next)
          setActive(null)
        }}
      />
      <section className="outcome" aria-label="Outcome">
        <div className={`decision ${outcome}`}>
          <h3>{labelOf(outcome)}</h3>
          {job.action && <p>{capitalized(job.action)}</p>}
        </div>
        {job.error && <p className="alert">{job.error}</p>}
        {job.markdown ? (
          <Summary markdown={job.markdown} citations={job.citations} active={active?.index ?? null} onCite={cite} />
        ) : (
          <p className="note">{WAITING[job.status]}</p>
        )}
      </section>
    </article>
  )
}
