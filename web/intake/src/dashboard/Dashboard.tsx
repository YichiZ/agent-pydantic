import { useEffect, useRef, type ReactNode } from 'react'
import { QueryClientProvider, useQuery } from '@tanstack/react-query'
import { useWaking } from '../api.ts'
import { lasting, receivedAt, WAKING } from '../labels.ts'
import { Menu } from '../Menu.tsx'
import { MISTAKES, type Tab } from '../queue/labels.ts'
import { useStaff } from '../session.ts'
import { queries, type Summary } from './data.ts'

export const Dashboard = () => (
  <QueryClientProvider client={queries}>
    <Numbers />
  </QueryClientProvider>
)

function Numbers() {
  const { userId, api } = useStaff()
  const { data, error, dataUpdatedAt, isPending, isFetching, refetch } = useQuery({
    queryKey: ['dashboard', userId],
    queryFn: ({ signal }) => api.load<Summary>('/api/dashboard', { signal }),
  })
  const retry = async (button: HTMLElement) => {
    const { isError } = await refetch()
    const { activeElement } = document
    if (!isError && (activeElement === button || activeElement === document.body)) heading.current?.focus() // the button goes away
  }
  const waking = useWaking(isPending)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), []) // the sign-in form had it and is gone
  return (
    <>
      <Menu at="dashboard" me={data?.me} />
      <main className="dashboard">
        <h1 ref={heading} tabIndex={-1}>
          Dashboard
        </h1>
        {error && (
          <p className="alert" role="alert">
            {data && `These numbers are from ${receivedAt(new Date(dataUpdatedAt).toISOString())}. `}
            {error.message}
          </p>
        )}
        {error && (
          <button type="button" className="plain" aria-busy={isFetching} onClick={(event) => void retry(event.currentTarget)}>
            Try again
          </button>
        )}
        <p className="note" role="status">
          {isPending && (waking ? WAKING : 'Loading the numbers')}
        </p>
        {data && (
          <>
            <Now now={data.now} at={dataUpdatedAt} />
            <Week week={data.week} />
            {data.team && <Team team={data.team} />}
          </>
        )}
      </main>
    </>
  )
}

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      {children}
    </section>
  )
}

function Now({ now, at }: { now: Summary['now']; at: number }) {
  const line = (count: number, text: string, list: Tab) => (
    <li>
      <a href={`/queue/?list=${list}`}>
        <b>{count}</b> {text}
      </a>
    </li>
  )
  return (
    <Section id="now" title="Needs you now">
      {now.todo === 0 && <p>{now.taken > 0 ? 'Nothing is free to take.' : 'Nothing to review.'}</p>}
      <ul className="counts">
        {now.todo > 0 && (
          <>
            {line(now.todo, 'free to take', 'todo')}
            {line(now.urgent, 'maybe urgent', 'todo')}
            {line(now.due, now.due === 1 ? 'follow-up due' : 'follow-ups due', 'todo')}
          </>
        )}
        {now.taken > 0 &&
          line(now.taken, `${now.todo > 0 ? 'more ' : ''}held by ${now.taken === 1 ? 'a colleague' : 'colleagues'}`, 'todo')}
        {now.mine > 0 && line(now.mine, 'you have taken', 'mine')}
        {now.waiting > 0 && line(now.waiting, "waiting for a doctor's office", 'waiting')}
      </ul>
      {now.oldest && <p>Oldest has waited {lasting((at - Date.parse(now.oldest)) / 1000)}.</p>}
      <a className="primary" href="/queue/">
        Open the queue
      </a>
    </Section>
  )
}

function Week({ week }: { week: Summary['week'] }) {
  return (
    <Section id="week" title="Last 7 days">
      {week.referrals === 0 ? (
        <p>No referrals.</p>
      ) : (
        <ul className="counts">
          <li>
            <b>{week.referrals}</b> {week.referrals === 1 ? 'referral' : 'referrals'}
          </li>
          <li className="ready">
            <b>{week.ready}</b> ready
          </li>
          <li className="needs_review">
            <b>{week.needs_review}</b> {week.needs_review === 1 ? 'needs review' : 'need review'}
          </li>
          <li className="missing_docs">
            <b>{week.missing_docs}</b> missing documents
          </li>
        </ul>
      )}
      <p>
        Typical time to a decision: {week.median_seconds === null ? 'Not enough yet' : lasting(week.median_seconds)}
        <span className="meta">
          {' '}
          ({week.decided === 1 ? '1 decision' : `${week.decided} decisions`})
        </span>
      </p>
    </Section>
  )
}

type TeamPart = NonNullable<Summary['team']>

function Team({ team: { agent, people } }: { team: TeamPart }) {
  const answered = agent.right + agent.wrong
  return (
    <Section id="team" title="Manager only">
      <p>
        {answered === 0
          ? 'No reviews say yet whether the agent was right.'
          : `The agent was right in ${agent.right} of ${answered} ${answered === 1 ? 'review' : 'reviews'}.`}{' '}
        {mostCommon(agent.mistakes)} {agent.unsure > 0 && `In ${agent.unsure}${answered ? ' more' : ''}, the reviewer couldn't tell.`}
      </p>
      <p className="meta">
        This counts only referrals that a person reviewed, since the start. If the agent wrongly called one ready, it doesn't show here.
      </p>
      <table>
        <thead>
          <tr>
            <th scope="col">Name</th>
            <th scope="col">Taken now</th>
            <th scope="col">Decided in 7 days</th>
          </tr>
        </thead>
        <tbody>
          {people.map(({ id, name, taken, decided }) => (
            <tr key={id}>
              <th scope="row">{name}</th>
              <td>{taken}</td>
              <td>{decided}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Section>
  )
}

/** All that share the first place, because none of them is the most common alone. */
function mostCommon(mistakes: TeamPart['agent']['mistakes']): string {
  if (mistakes.length === 0) return ''
  const { count } = mistakes[0]
  const top = mistakes.filter((each) => each.count === count).map(({ what }) => MISTAKES[what].toLowerCase())
  return top.length === 1 ? `Most common mistake: ${top[0]} (${count}).` : `Most common mistakes: ${top.join(', ')} (${count} each).`
}
