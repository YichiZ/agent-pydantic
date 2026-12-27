import { expect, test } from 'vitest'

const published = Object.keys(import.meta.glob('/public/**/*'))
const pages: Record<string, string> = {
  ...import.meta.glob<string>('/index.html', { eager: true, query: '?raw', import: 'default' }),
  ...import.meta.glob<string>('/{dashboard,queue,viewer}/index.html', { eager: true, query: '?raw', import: 'default' }),
}

test('the site publishes no referral data: one icon, and pages that load it only after signing in', () => {
  expect(published).toEqual(['/public/favicon.svg']) // anything new here is open to everybody
  expect(Object.keys(pages).sort()).toEqual(['/dashboard/index.html', '/index.html', '/queue/index.html', '/viewer/index.html'])
  for (const [path, html] of Object.entries(pages)) {
    expect(html).not.toMatch(/\/api\/|received_at|(fax|email)-\d{4}-/)
    if (path !== '/index.html') expect(html.match(/<body>([^]*)<\/body>/)?.[1].replace(/<[^>]*>/g, '').trim()).toBe('')
  }
})
