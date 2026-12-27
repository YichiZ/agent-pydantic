import type { ReactNode } from 'react'
import { hasEnded, type JobDetail, type Run, type Shown } from './api.ts'
import { FaxPane } from './FaxPane.tsx'
import { capitalized, labelOf, nameOf, outcomeOf, receivedAt, sourceOf } from './labels.ts'
import type { LoadImage } from './PageView.tsx'
import { Summary } from './Summary.tsx'

const WAITING: Partial<Record<JobDetail['status'], string>> = {
  pending: 'This referral is waiting to be read. Refresh to check again.',
  in_progress: 'This referral is being read now. Refresh to check again.',
  cancelled: 'Reading this referral was cancelled, so there is no outcome.',
  failed: 'This referral could not be read, so there is no outcome. Handle it by hand.',
  completed: 'This referral has no summary.',
}

const NO_RESULT: Partial<Record<JobDetail['status'], string>> = {
  failed: "This run failed, so it has no outcome. The result in the list hasn't changed.",
  cancelled: "This run was cancelled, so it has no outcome. The result in the list hasn't changed.",
  completed: 'This run has no summary.',
}

type Props = {
  job: JobDetail | Run
  /** What the reader chose to see, or null for the first page. */
  shown: Shown | null
  onShow: (shown: Shown) => void
  /** Starting a run, or its steps. */
  children?: ReactNode
  loadImage?: LoadImage
}

export function Referral({ job, shown, onShow, children, loadImage }: Props) {
  const has = (page: number) => job.pages.some((candidate) => candidate.page === page)
  const current: Shown =
    shown && has(shown.page) ? shown : { page: job.pages[0]?.page ?? 1, cite: shown?.cite ?? null }
  const { cite } = current
  const onCite = (index: number) => {
    const { page } = job.citations[index]
    onShow({ page: has(page) ? page : current.page, cite: index })
  }

  const from = job.sender?.fax ?? job.sender?.email
  const outcome = outcomeOf(job)
  const isRun = 'steps' in job
  const running = isRun && !hasEnded(job)

  return (
    <article className="referral">
      <header className="heading">
        <h2>{nameOf(job)}</h2>
        <p className="meta">
          {job.source && job.received_at ? (
            <>
              {sourceOf({ source: job.source })}
              {from && ` from ${from}`}
              {job.recipient && ` to ${job.recipient}`}, received {receivedAt(job.received_at)}
            </>
          ) : (
            'Not read yet'
          )}
        </p>
      </header>
      <FaxPane
        pages={job.pages}
        citations={job.citations}
        shown={current}
        empty={running ? 'The pages appear here once they are read.' : 'This referral has no pages.'}
        onPage={(next) => onShow({ page: next, cite: null })}
        loadImage={loadImage}
      />
      <section className="outcome" aria-label="Outcome">
        <div className={`decision ${outcome}`}>
          <h3>{labelOf(outcome)}</h3>
          {job.action && <p>{capitalized(job.action)}</p>}
        </div>
        {children}
        {job.error && <p className="alert">{job.error}</p>}
        {job.markdown ? (
          <Summary markdown={job.markdown} citations={job.citations} active={typeof cite === 'number' ? cite : null} onCite={onCite} />
        ) : (
          <p className="note">{running ? 'The outcome appears here when the run ends.' : (isRun ? NO_RESULT : WAITING)[job.status]}</p>
        )}
      </section>
    </article>
  )
}
