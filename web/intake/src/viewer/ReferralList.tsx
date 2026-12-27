import { useEffect, useRef, type RefObject } from 'react'
import type { Job } from '../api.ts'
import { labelOf, nameOf, outcomeOf, receivedAt, sourceOf, totals } from '../labels.ts'

type Props = {
  heading: RefObject<HTMLHeadingElement | null>
  jobs?: Job[]
  error?: string
  loading: boolean
  selected: string | null
  /** The viewer on this machine, where the reader can also add referrals. */
  local: boolean
  /** The chat lies over the list. */
  covered: boolean
  onRefresh: () => void
}

export function ReferralList({ heading, jobs, error, loading, selected, local, covered, onRefresh }: Props) {
  // A link or a reload can open a referral far down the list. Only the list scrolls, not the page.
  const nav = useRef<HTMLElement>(null)
  const loaded = jobs !== undefined
  useEffect(() => {
    const row = nav.current?.querySelector('[aria-current]')
    if (!nav.current || !row) return
    const outer = nav.current.getBoundingClientRect()
    const inner = row.getBoundingClientRect()
    if (inner.top >= outer.top && inner.bottom <= outer.bottom) return
    nav.current.scrollTop += inner.top - outer.top - (outer.height - inner.height) / 2
  }, [selected, loaded])

  return (
    <nav className="list" aria-label="Referrals" ref={nav} inert={covered}>
      <header>
        <h1 ref={heading} tabIndex={-1}>
          Referrals
        </h1>
        <button type="button" className="plain" onClick={onRefresh} aria-busy={loading}>
          Refresh
        </button>
      </header>
      {error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}
      {!jobs && !error && <p className="note">Loading referrals</p>}
      {jobs?.length === 0 && !local && <p className="note">No referrals yet.</p>}
      {jobs?.length === 0 && local && (
        <div className="empty">
          <p>No referrals yet. To add the ones in the events folder, run this command, then refresh:</p>
          <code>uv run python -m agents.intake run agents/intake/events/*.pdf</code>
        </div>
      )}
      {jobs && jobs.length > 0 && (
        <>
          <ul className="totals" aria-label="Totals">
            {totals(jobs).map(({ outcome, count }) => (
              <li key={outcome}>
                <b>{count}</b> {labelOf(outcome)}
              </li>
            ))}
          </ul>
          <ol className="jobs" aria-label="Newest first">
            {jobs.map((job) => (
              <li key={job.id}>
                <a href={`#${job.id}`} aria-current={job.id === selected ? 'page' : undefined}>
                  <span className="name">{nameOf(job)}</span>{' '}
                  <span className={`tag ${outcomeOf(job)}`}>{labelOf(outcomeOf(job))}</span>{' '}
                  <span className="meta">
                    {sourceOf(job)}, {receivedAt(job.received_at)}
                  </span>
                </a>
              </li>
            ))}
          </ol>
        </>
      )}
    </nav>
  )
}
