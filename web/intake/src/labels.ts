import type { Job, Step } from './api.ts'

const DECISIONS = { ready: 'Ready', needs_review: 'Needs review', missing_docs: 'Missing documents' }
const STATUSES = {
  pending: 'Pending',
  in_progress: 'In progress',
  failed: 'Failed',
  cancelled: 'Cancelled',
  completed: 'No clear outcome', // completed, but the summary names no known outcome
}

export type Outcome = keyof typeof DECISIONS | keyof typeof STATUSES

export const outcomeOf = (job: Pick<Job, 'status' | 'decision'>): Outcome => (job.status === 'completed' && job.decision) || job.status

export const labelOf = (outcome: Outcome): string => ({ ...DECISIONS, ...STATUSES })[outcome]

/** How many referrals have each outcome. The three decisions are always listed, the rest only when there are any. */
export function totals(jobs: Job[]): { outcome: Outcome; count: number }[] {
  const outcomes = [...Object.keys(DECISIONS), ...Object.keys(STATUSES)] as Outcome[]
  return outcomes
    .map((outcome) => ({ outcome, count: jobs.filter((job) => outcomeOf(job) === outcome).length }))
    .filter(({ outcome, count }) => count > 0 || outcome in DECISIONS)
}

export const nameOf = (job: Pick<Job, 'title' | 'event_id'>): string => job.title ?? job.event_id

export const sourceOf = (job: Pick<Job, 'source'>): string => (job.source === 'fax' ? 'Fax' : 'Email')

/** The clinic's own clock time, so it matches the time printed on the fax. A UTC time is shown in local time. */
export function receivedAt(iso: string): string {
  const clinicOffset = /[+-](?!00:?00$)\d\d:?\d\d$/.test(iso)
  const date = new Date(clinicOffset ? `${iso.slice(0, 19)}Z` : iso)
  return date.toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZone: clinicOffset ? 'UTC' : undefined,
  })
}

export const STEPS: Record<Step['step'], string> = {
  read: 'Read the fax',
  agent: 'Check the referral',
  finish: 'Save the result',
}

export const STEP_STATUSES: Record<Step['status'], { mark: string; label: string }> = {
  pending: { mark: '○', label: 'waiting' },
  in_progress: { mark: '…', label: 'working' },
  completed: { mark: '✓', label: 'done' },
  failed: { mark: '✗', label: 'failed' },
}

export const secondsOf = (seconds: number): string => (seconds < 1 ? 'under 1 s' : `${Math.round(seconds)} s`)

export const WAKING = 'The server is waking up. This can take about 20 seconds.'
