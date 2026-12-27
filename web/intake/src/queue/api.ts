import type { JobDetail, Me, Person } from '../api.ts'
import type { StaffApi } from '../staffApi.ts'

export type Decision = 'approved' | 'ask_office' | 'rejected'
export type AgentAnswer = 'right' | 'wrong' | 'unsure'
export type Mistake = 'patient' | 'exam' | 'insurance' | 'documents' | 'urgency' | 'not_needed' | 'other'
export type Review = {
  by: Person
  taken_at: string
  decision: Decision | null
  note: string | null
  decided_at: string | null
  closed_at: string | null
  closed_why: 'released' | 'timed_out' | 'reopened' | 'rerun' | 'followed_up' | null
  /** Who released or reopened it: its own holder, or a manager. */
  closed_by: Person | null
  /** A plain date, such as "2026-12-28". */
  follow_up_on: string | null
  agent: AgentAnswer | null
  agent_wrong: Mistake[] | null
}
export type Task = {
  id: string
  event_id: string
  /** The run's start time. A change is refused if it was meant for an older run. */
  run: string
  title: string | null
  action: string | null
  source: 'fax' | 'email'
  received_at: string
  maybe_urgent: boolean
  state: 'todo' | 'taken' | 'waiting' | 'done'
  /** The open or decided one. Under 'todo' it is a question to the office whose follow-up date has come. */
  review: Review | null
}
export type TaskList = { me: Me; tasks: Task[] }
export type TaskDetail = { task: Task; job: JobDetail; history: Review[] }
export type Action =
  | { verb: 'take' | 'release' | 'reopen' }
  | {
      verb: 'decide'
      decision: Decision
      note: string
      agent: AgentAnswer
      agent_wrong: Mistake[]
      follow_up_on: string | null
    }

/** A manager can release or reopen what is somebody else's, so a refusal can be about the role. */
export const act = (api: StaffApi, { id, run, review }: Task, { verb, ...body }: Action) =>
  api.post<{ task: Task }>(
    `/api/queue/${id}/${verb}`,
    // A Take says which question to the office is on screen, so that an old list can't end a newer one.
    { run, ...body, ...(verb === 'take' && { asked: review?.taken_at ?? null }) },
    { byRole: true },
  )
