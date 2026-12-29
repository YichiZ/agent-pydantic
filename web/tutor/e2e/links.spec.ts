import { expect, test, type Page } from '@playwright/test'
import { fakeSupabase, LINK_PASSAGES, logIn, PROJECT, USER } from './fake-supabase'

const POLLED = { timeout: 15_000 }  // the Knowledge Base polls every 3 s
const added = (page: Page) => page.getByRole('region', { name: 'Added by you' })
const dialog = (page: Page) => page.getByRole('dialog')
const row = (page: Page, text: string) => added(page).getByRole('listitem').filter({ hasText: text })

async function openKb(page: Page) {
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Knowledge Base' }).click()
  await expect(page.getByRole('heading', { name: 'Knowledge Base', level: 1 })).toBeVisible()
}

const GUIDE = { id: 'src-guide', kind: 'web' as const, name: 'Caching Guide', origin: 'https://example.com/caching-guide',
  status: 'ready', byte_size: 18_432, db_bytes: 51_200, meta: { passages: 9, parse_mode: 'web', indexed_at: '2026-12-03T00:00:00Z' } }

test('Add Sources: links are checked before submit, then go Pending/Indexing… to Ready under their page title', async ({ page }) => {
  const store = await fakeSupabase(page, { uploads: { sources: [GUIDE] } })
  await logIn(page)
  await openKb(page)
  await page.getByRole('button', { name: 'Add Sources' }).click()
  await expect(dialog(page)).toContainText('https links only, one per line')
  await dialog(page).getByLabel('Links').fill([
    'https://example.com/write-policies', 'http://example.com/insecure', 'https://example.com/write-policies/',
    'https://example.com/caching-guide#top', 'https://example.org/cache-stampedes',
  ].join('\n'))
  const list = dialog(page).getByRole('list', { name: 'Links to add' })
  await expect(list.getByRole('alert')).toHaveText([
    'Only https:// links can be added.', 'This link is listed twice.', 'This link is already in this project.',
  ])
  await dialog(page).getByRole('button', { name: 'Add & Index' }).click()
  await expect(dialog(page)).toHaveCount(0)

  expect(store.links.inserts).toEqual([
    { project_id: PROJECT.id, name: 'example.com/write-policies', kind: 'web', origin: 'https://example.com/write-policies', byte_size: 0 },
    { project_id: PROJECT.id, name: 'example.org/cache-stampedes', kind: 'web', origin: 'https://example.org/cache-stampedes', byte_size: 0 },
  ])
  expect(store.links.indexed).toEqual([['src-l1', 'src-l2']])
  const first = row(page, 'example.com')
    .filter({ has: page.getByRole('link', { name: /Open .* \(new tab\)/ }) }).filter({ hasNotText: 'Caching Guide' })
  await expect(first).toContainText('Indexing…')
  await expect(row(page, 'Write Policies')).toContainText(new RegExp(`Ready.*${LINK_PASSAGES} passages.*50 KB of text`), POLLED)
  await expect(row(page, 'Cache Stampedes')).toContainText('example.org')
  await expect(row(page, 'Write Policies').getByRole('link', { name: 'Open Write Policies (new tab)' }))
    .toHaveAttribute('href', 'https://example.com/write-policies')
})

test('Refresh re-fetches a ready link; Download gets its snapshot; Delete removes the snapshot', async ({ page }) => {
  const store = await fakeSupabase(page, { uploads: { sources: [GUIDE] } })
  await logIn(page)
  await openKb(page)
  await expect(row(page, 'Caching Guide')).toContainText(/Ready.*9 passages.*50 KB of text/)
  await expect(row(page, 'Caching Guide')).toContainText('example.com')
  // With a mouse the row's icons wait for hover or focus.
  const icon = added(page).getByRole('button', { name: 'Download Caching Guide' })
  await expect(icon.locator('..')).toHaveCSS('opacity', '0')
  await row(page, 'Caching Guide').hover()
  await expect(icon.locator('..')).toHaveCSS('opacity', '1')

  await added(page).getByRole('button', { name: 'More for Caching Guide' }).click()
  await page.getByRole('menuitem', { name: 'Refresh' }).click()
  await expect(row(page, 'Caching Guide')).toContainText('Indexing…')
  expect(store.links.indexed).toEqual([['src-guide']])
  await expect(row(page, 'Caching Guide')).toContainText(new RegExp(`Ready.*${LINK_PASSAGES} passages`), POLLED)

  const download = page.waitForEvent('download')
  await added(page).getByRole('button', { name: 'Download Caching Guide' }).click()
  expect((await download).suggestedFilename()).toBe('Caching Guide.md')
  expect(store.uploads.signed).toEqual([`${USER.id}/src-guide.md`])

  await added(page).getByRole('button', { name: 'More for Caching Guide' }).click()
  await page.getByRole('menuitem', { name: 'Delete' }).click()
  await dialog(page).getByRole('button', { name: 'Delete source' }).click()
  await expect(page.getByText('Caching Guide')).toHaveCount(0)
  expect(store.uploads.removed).toEqual([`${USER.id}/src-guide.md`])
})

test('a failed link shows its reason and Refresh; a failed Refresh says the last copy is still searchable', async ({ page }) => {
  const store = await fakeSupabase(page, {
    uploads: {
      sources: [
        { id: 'src-wall', kind: 'web', name: 'news.example.com/login-wall', origin: 'https://news.example.com/login-wall',
          status: 'failed', byte_size: 0, meta: { error: 'needs_login' } },
        { ...GUIDE, id: 'src-flaky', name: 'Flaky Page', origin: 'https://example.com/flaky-page', status: 'failed',
          meta: { ...GUIDE.meta, error: 'http_503' } },
      ],
    },
  })
  await logIn(page)
  await openKb(page)
  const wall = row(page, 'login-wall')
  await expect(wall).toContainText("Couldn't read this page: it may need a login or JavaScript.")
  await expect(wall.getByRole('button', { name: 'Download news.example.com/login-wall' })).toHaveCount(0)
  await expect(row(page, 'Flaky Page')).toContainText('The page returned HTTP 503. The last copy is still searchable.')
  await row(page, 'Flaky Page').getByRole('button', { name: 'Refresh Flaky Page' }).click()
  expect(store.links.indexed).toEqual([['src-flaky']])
  await expect(row(page, 'Flaky Page')).toContainText('Indexing…')
})

test('New project with a link', async ({ page }) => {
  const store = await fakeSupabase(page)
  await logIn(page)
  await page.getByRole('button', { name: `Project: ${PROJECT.name}` }).click()
  await page.getByRole('button', { name: 'New project' }).click()
  await dialog(page).getByLabel('Name').fill('Caching')
  await dialog(page).getByLabel('Links').fill('https://example.com/write-policies')
  await dialog(page).getByRole('button', { name: 'Create project' }).click()
  await expect(page.getByRole('button', { name: 'Project: Caching' })).toBeVisible()
  expect(store.links.inserts).toEqual([expect.objectContaining({ project_id: 'proj-new-1', kind: 'web' })])
  await openKb(page)
  await expect(row(page, 'Write Policies')).toContainText('Ready', POLLED)
})
