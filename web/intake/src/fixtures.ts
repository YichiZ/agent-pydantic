import type { Job, JobDetail } from './api.ts'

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
