import type { Person } from '../api.ts'
import { lasting, receivedAt, unlessThisYear } from '../labels.ts'
import type { AgentAnswer, Decision, Mistake, Review, Task } from './api.ts'

export const DECISIONS: Record<Decision, { button: string; done: string; means: string }> = {
  approved: { button: 'Approve', done: 'Approved', means: "The problem is settled. This isn't the insurer's approval: if one is needed, that request is still yours to send." },
  ask_office: {
    button: "Ask the doctor's office",
    done: "Marked to ask the doctor's office",
    means: 'Something is missing or wrong. Needs a follow-up date.',
  },
  rejected: { button: 'Reject', done: 'Rejected', means: "This referral won't go ahead." },
}

export const ANSWERS: Record<AgentAnswer, string> = { right: 'Yes', wrong: 'No', unsure: "Can't tell yet" }

export const MISTAKES: Record<Mistake, string> = {
  patient: 'Patient',
  exam: 'Exam',
  insurance: 'Insurance rule',
  documents: 'Missing document',
  urgency: 'Urgency',
  not_needed: "It didn't need a person",
  other: 'Something else',
}

export const TABS = { todo: 'To do', mine: 'Mine', waiting: 'Waiting', done: 'Done' }
export type Tab = keyof typeof TABS

const CLOSED: Record<NonNullable<Review['closed_why']>, string> = {
  released: 'Released',
  timed_out: 'Ended after 30 minutes without activity',
  reopened: 'Reopened',
  rerun: 'Ended because the referral was run again',
  followed_up: 'Taken again to follow up',
}

export const isMine = (task: Task, me: Person): boolean => task.state === 'taken' && task.review?.by.id === me.id

/** A referral held by someone else stays under To do, so that nobody wonders where it went. */
export const tabOf = (task: Task, me: Person): Tab => (task.state === 'taken' ? (isMine(task, me) ? 'mine' : 'todo') : task.state)

/** The office was asked, and the follow-up date has come. */
export const isDue = (task: Task): boolean => task.state === 'todo' && task.review?.decision === 'ask_office'

/** "Mon, Dec 28" for "2026-12-28", in every time zone. */
export function dayOf(plain: string): string {
  const date = new Date(`${plain}T00:00:00Z`)
  const year = unlessThisYear(date.getUTCFullYear())
  return date.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric', year, timeZone: 'UTC' })
}

export function heldFor(takenAt: string): string {
  return lasting((Date.now() - Date.parse(takenAt)) / 1000)
}

/** "Approved by Ben, Dec 25, 1:20 PM", or null while nothing is decided. */
export function decidedLine({ decision, decided_at, by }: Review, me?: Person): string | null {
  if (!decision) return null
  return `${DECISIONS[decision].done} by ${by.id === me?.id ? 'you' : by.name}${decided_at ? `, ${receivedAt(decided_at)}` : ''}`
}

/** What the employee said about the agent, or null for a review without an answer. */
export function agentLine({ agent, agent_wrong }: Review): string | null {
  if (agent === 'right') return 'The agent was right.'
  if (agent === 'unsure') return "Couldn't tell whether the agent was right."
  if (agent !== 'wrong') return null
  return `The agent was wrong about: ${(agent_wrong ?? []).map((mistake) => MISTAKES[mistake].toLowerCase()).join(', ')}.`
}

/** "Released by Cy, Dec 25, 1:20 PM". Names nobody if the holder did it. */
export function closedLine({ by, closed_why, closed_at, closed_by }: Review, me: Person): string | null {
  if (!closed_why) return null
  const steppedIn = closed_by && closed_by.id !== by.id ? ` by ${closed_by.id === me.id ? 'you' : closed_by.name}` : ''
  return `${CLOSED[closed_why]}${steppedIn}${closed_at ? `, ${receivedAt(closed_at)}` : ''}`
}
