// Status page: polls GET /api/events every 2 seconds; clicking a row loads GET /api/events/{id}.
// Event content is inserted with textContent only, never as HTML.

interface EventRow {
  id: number
  source: string
  created_at: string
  status: string
  tenant_id: string | null
  client_id: string | null
  evidence: string | null
  error: string | null
  attempts: number
}

const STATUSES = ['new', 'working', 'done', 'unmatched', 'failed']
const counts = document.querySelector<HTMLParagraphElement>('#counts')!
const tbody = document.querySelector<HTMLTableSectionElement>('#events')!
const detail = document.querySelector<HTMLPreElement>('#detail')!

function cell(value: unknown): HTMLTableCellElement {
  const td = document.createElement('td')
  td.textContent = value == null ? '' : String(value)
  return td
}

async function refresh(): Promise<void> {
  const response = await fetch('/api/events')
  if (!response.ok) return
  const data: { counts: Record<string, number>; events: EventRow[] } = await response.json()
  counts.textContent = STATUSES.map((status) => `${status}: ${data.counts[status] ?? 0}`).join('   ')
  tbody.replaceChildren(
    ...data.events.map((event) => {
      const row = document.createElement('tr')
      row.append(
        ...[event.id, event.source, event.created_at, event.status, event.tenant_id, event.client_id,
          event.error ?? event.evidence, event.attempts].map(cell),
      )
      row.addEventListener('click', () => void showDetail(event.id))
      return row
    }),
  )
}

async function showDetail(id: number): Promise<void> {
  const response = await fetch(`/api/events/${id}`)
  detail.textContent = response.ok ? JSON.stringify(await response.json(), null, 2) : `Event ${id}: ${response.status}`
}

void refresh()
setInterval(() => void refresh(), 2000)
