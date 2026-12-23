import type { Job, JobDetail, Run } from './api.ts'

// Made-up referrals for the tests.
export const job = (over: Partial<Job> = {}): Job => ({
  id: 'job-a',
  event_id: 'fax-a',
  source: 'fax',
  received_at: '2026-12-21T08:12:00-05:00',
  status: 'completed',
  decision: 'ready',
  title: 'Ann Able, MRI knee',
  action: 'schedule the exam',
  error: null,
  ...over,
})

export const detail = (over: Partial<JobDetail> = {}): JobDetail => ({
  ...job(),
  sender: { fax: '+1-555-0142', email: null },
  recipient: 'Northside Imaging',
  seconds: 11.5,
  cost_usd: 0.0048,
  started_at: '2026-12-21T09:00:00Z',
  markdown: '**Next action:** call.\n\n## Patient\n- DOB: ["03/05/1982"](#cite-0)\n- Member ID: ["AET1"](#cite-1)\n',
  citations: [
    { page: 1, quote: '03/05/1982', found: true, boxes: [[0.5, 0.25, 0.75, 0.3]] },
    {
      page: 2,
      quote: 'AET1',
      found: true,
      boxes: [
        [0.1, 0.2, 0.3, 0.25],
        [0.1, 0.3, 0.2, 0.35],
      ],
    },
  ],
  pages: [
    { page: 1, text: 'DOB: 03/05/1982', image_url: '/api/jobs/job-a/pages/1.png' },
    { page: 2, text: 'Member ID: AET1', image_url: '/api/jobs/job-a/pages/2.png' },
  ],
  ...over,
})

export const run = (over: Partial<Run> = {}): Run => ({
  ...detail({ id: 'r1' }),
  pages: detail().pages.map((page) => ({ ...page, image_url: `/api/runs/r1/pages/${page.page}.png` })),
  steps: [
    { step: 'read', status: 'completed', seconds: 3.1 },
    { step: 'agent', status: 'completed', seconds: 14.4 },
    { step: 'finish', status: 'completed', seconds: 0.2 },
  ],
  ...over,
})

/** A run as the API reports it before the fax is read. */
export const newRun = (over: Partial<Run> = {}): Run =>
  run({
    status: 'pending',
    decision: null,
    title: null,
    action: null,
    source: null,
    received_at: null,
    sender: null,
    recipient: null,
    started_at: null,
    seconds: null,
    markdown: null,
    citations: [],
    pages: [],
    steps: (['read', 'agent', 'finish'] as const).map((step) => ({ step, status: 'pending', seconds: null })),
    ...over,
  })

export type Reply = { status?: number; body: unknown }
export type Call = { method: string; url: string; body: unknown }

/** Stands in for `fetch`. `answer` gets each call; undefined means the network failed. */
export function fakeFetch(answer: (call: Call) => Reply | Promise<Reply> | undefined) {
  const calls: Call[] = []
  const fetch = async (url: string, init: RequestInit = {}) => {
    const call = { method: init.method ?? 'GET', url, body: init.body ? JSON.parse(String(init.body)) : undefined }
    calls.push(call)
    const reply = answer(call)
    if (!reply) throw new TypeError('Failed to fetch')
    const { status = 200, body } = await reply
    return new Response(JSON.stringify(body), { status })
  }
  return { fetch, calls }
}
