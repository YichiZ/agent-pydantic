import { ANA, detail } from '../fixtures.ts'
import type { Review, Task, TaskDetail } from './api.ts'

// Made-up tasks for the tests.
export const RUN = '2026-12-21T09:00:00Z'

export const review = (over: Partial<Review> = {}): Review => ({
  by: ANA,
  taken_at: '2026-12-25T17:48:00Z',
  decision: null,
  note: null,
  decided_at: null,
  closed_at: null,
  closed_why: null,
  closed_by: null,
  follow_up_on: null,
  agent: null,
  agent_wrong: null,
  ...over,
})

export const task = (over: Partial<Task> = {}): Task => ({
  id: 'job-a',
  event_id: 'fax-a',
  run: RUN,
  title: 'Chest CT',
  action: 'order is marked STAT',
  source: 'fax',
  received_at: '2026-12-21T08:12:00-05:00',
  maybe_urgent: false,
  state: 'todo',
  review: null,
  ...over,
})

export const taskDetail = (over: Partial<Task> = {}, history: Review[] = []): TaskDetail => {
  const opened = task(over)
  return {
    task: opened,
    job: detail({
      id: opened.id,
      title: opened.title,
      decision: 'needs_review',
      started_at: opened.run,
      pages: [1, 2].map((page) => ({ page, text: `Text ${page}`, image_url: `/api/queue/${opened.id}/pages/${page}.png` })),
    }),
    history,
  }
}
