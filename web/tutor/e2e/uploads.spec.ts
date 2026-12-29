import { expect, test, type Page } from '@playwright/test'
import { fakeSupabase, logIn, PROJECT, READY_PASSAGES, USER } from './fake-supabase'

const MB = 1_048_576
const pdf = (name: string, bytes = 2048) => ({ name, mimeType: 'application/pdf', buffer: Buffer.alloc(bytes, 'x') })
const POLLED = { timeout: 15_000 }  // the Knowledge Base polls every 3 s

async function openKb(page: Page) {
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Knowledge Base' }).click()
  await expect(page.getByRole('heading', { name: 'Knowledge Base', level: 1 })).toBeVisible()
}
const added = (page: Page) => page.getByRole('region', { name: 'Added by you' })
const dialog = (page: Page) => page.getByRole('dialog')

test('Add Sources: a picked PDF goes Pending, Indexing…, then Ready', async ({ page }) => {
  const store = await fakeSupabase(page)
  await logIn(page)
  await openKb(page)
  await page.getByRole('button', { name: 'Add Sources' }).click()
  await expect(dialog(page)).toContainText('25 of 25 MB left · Files: 25 of 25 MB left')
  await dialog(page).getByLabel('Choose PDFs').setInputFiles(pdf('paper.pdf'))
  await expect(dialog(page).getByRole('list', { name: 'Chosen files' })).toContainText('paper.pdf')
  await dialog(page).getByRole('button', { name: 'Add & Index' }).click()
  await expect(dialog(page)).toHaveCount(0)

  expect(store.uploads.inserts).toEqual([{ project_id: PROJECT.id, name: 'paper.pdf', kind: 'pdf', origin: 'paper.pdf', byte_size: 2048 }])
  expect(store.uploads.uploaded).toEqual([`${USER.id}/src-u1.pdf`])
  expect(store.uploads.indexed).toEqual([['src-u1']])
  const row = added(page).getByRole('listitem').filter({ hasText: 'paper.pdf' })
  await expect(row).toContainText('Pending')
  await expect(row).toContainText('Indexing…', POLLED)
  await expect(row).toContainText(new RegExp(`Ready.*${READY_PASSAGES} passages.*1[.]2 MB of text`), POLLED)
  await expect(page.getByText('23.8 of 25 MB left · Files: 25 of 25 MB left')).toBeVisible()  // usage refreshed
})

test('Add Sources refuses a file over 25 MB or over the file storage left, before any upload', async ({ page }) => {
  const store = await fakeSupabase(page, { uploads: { filesUsed: 24.5 * MB } })
  await logIn(page)
  await openKb(page)
  await page.getByRole('button', { name: 'Add Sources' }).click()
  await dialog(page).getByLabel('Choose PDFs').setInputFiles([pdf('huge.pdf', 25 * MB + 1), pdf('medium.pdf', MB),
    { name: 'notes.txt', mimeType: 'text/plain', buffer: Buffer.from('hi') }])
  const list = dialog(page).getByRole('list', { name: 'Chosen files' })
  await expect(list.getByRole('alert')).toHaveText([
    'This PDF is over 25 MB. Try splitting or compressing it.',
    'Not enough file storage left (0.5 of 25 MB). Remove a source to make room.',
    "This isn't a PDF. Only PDF files can be added.",
  ])
  await expect(dialog(page).getByRole('button', { name: 'Add & Index' })).toBeDisabled()
  expect(store.uploads.inserts).toEqual([])
})

test('an upload Storage refuses shows Try again and removes its row', async ({ page }) => {
  const store = await fakeSupabase(page)
  await logIn(page)
  await openKb(page)
  await page.getByRole('button', { name: 'Add Sources' }).click()
  await dialog(page).getByLabel('Choose PDFs').setInputFiles(pdf('upload-fail.pdf'))
  await dialog(page).getByRole('button', { name: 'Add & Index' }).click()
  await expect(dialog(page).getByRole('alert')).toContainText('The upload failed')
  await expect(dialog(page).getByRole('button', { name: 'Try again' })).toBeVisible()
  expect(store.sources.filter((s) => s.name === 'upload-fail.pdf')).toEqual([])
  await dialog(page).getByRole('button', { name: 'Try again' }).click()
  await expect.poll(() => store.uploads.inserts.length).toBe(2)
})

const PAPER = { id: 'src-paper', name: 'paper.pdf', status: 'ready', db_bytes: 2 * MB, meta: { passages: 30, indexed_at: '2026-12-03T00:00:00Z' } }

test('rename a PDF; a duplicate name is refused', async ({ page }) => {
  await fakeSupabase(page, { uploads: { sources: [PAPER, { id: 'src-other', name: 'other.pdf' }] } })
  await logIn(page)
  await openKb(page)
  await added(page).getByRole('button', { name: 'More for paper.pdf' }).click()
  await page.getByRole('menuitem', { name: 'Rename' }).click()
  await dialog(page).getByLabel('Name').fill('other.pdf')
  await dialog(page).getByRole('button', { name: 'Save' }).click()
  await expect(dialog(page).getByRole('alert')).toHaveText('A source with this name already exists in this project.')
  await dialog(page).getByLabel('Name').fill('Caching paper.pdf')
  await dialog(page).getByRole('button', { name: 'Save' }).click()
  await expect(added(page).getByText('Caching paper.pdf', { exact: true })).toBeVisible()
  await expect(added(page).getByRole('listitem').filter({ hasText: 'Caching paper.pdf' })).toContainText(/Ready.*30 passages.*2 MB of text/)
})

test('delete a PDF after confirming; its Storage file is removed', async ({ page }) => {
  const store = await fakeSupabase(page, { uploads: { sources: [PAPER] } })
  await logIn(page)
  await openKb(page)
  await added(page).getByRole('button', { name: 'More for paper.pdf' }).click()
  await page.getByRole('menuitem', { name: 'Delete' }).click()
  await expect(dialog(page)).toContainText("Delete paper.pdf?Its passages and quiz history go too. This can't be undone.")
  await dialog(page).getByRole('button', { name: 'Delete source' }).click()
  await expect(dialog(page)).toHaveCount(0)
  await expect(page.getByText('paper.pdf')).toHaveCount(0)
  expect(store.uploads.removed).toEqual([`${USER.id}/src-paper.pdf`])
})

test('download a PDF through a signed URL for its stored path', async ({ page }) => {
  const store = await fakeSupabase(page, { uploads: { sources: [PAPER] } })
  await logIn(page)
  await openKb(page)
  const download = page.waitForEvent('download')
  await added(page).getByRole('button', { name: 'Download paper.pdf' }).click()
  expect((await download).suggestedFilename()).toBe('paper.pdf')
  expect(store.uploads.signed).toEqual([`${USER.id}/src-paper.pdf`])
  await expect(page.getByRole('button', { name: /Download/ })).toHaveCount(1)  // starter rows have none
})

test('a failed PDF shows its reason; Retry re-indexes it', async ({ page }) => {
  const store = await fakeSupabase(page, {
    uploads: { sources: [{ id: 'src-scan', name: 'broken scan.pdf', status: 'failed', meta: { error: 'no_text' } }] },
  })
  await logIn(page)
  await openKb(page)
  const row = added(page).getByRole('listitem').filter({ hasText: 'broken scan.pdf' })
  await expect(row).toContainText('Failed')
  await expect(row).toContainText('No selectable text found (this PDF may be a scanned image)')
  await row.getByRole('button', { name: 'Retry broken scan.pdf' }).click()
  await expect(row).toContainText('Pending')
  expect(store.uploads.indexed).toEqual([['src-scan']])
  await expect(row).toContainText(new RegExp(`Ready.*${READY_PASSAGES} passages`), POLLED)
  await expect(row.getByRole('button', { name: /Retry/ })).toHaveCount(0)
})

test('New project: name and a PDF, then it opens with the PDF indexing', async ({ page }) => {
  const store = await fakeSupabase(page)
  await logIn(page)
  await page.getByRole('button', { name: `Project: ${PROJECT.name}` }).click()
  await page.getByRole('button', { name: 'New project' }).click()
  await expect(dialog(page)).toContainText('2 of 2 new projects left this month')
  await expect(dialog(page).getByRole('button', { name: 'Start from AI Engineering' })).toBeVisible()
  await dialog(page).getByLabel('Name').fill('Databases')
  await dialog(page).getByLabel('Choose PDFs').setInputFiles(pdf('ddia.pdf'))
  await dialog(page).getByRole('button', { name: 'Create project' }).click()
  await expect(page.getByRole('button', { name: 'Project: Databases' })).toBeVisible()
  expect(store.uploads.inserts).toEqual([expect.objectContaining({ project_id: 'proj-new-1', name: 'ddia.pdf' })])
  await openKb(page)
  await expect(added(page)).toContainText('ddia.pdf')
})

test('New project: with no new projects left, Create is off and Start from still works', async ({ page }) => {
  await fakeSupabase(page, { uploads: { projectsUsed: 2 } })
  await logIn(page)
  await page.getByRole('button', { name: `Project: ${PROJECT.name}` }).click()
  await page.getByRole('button', { name: 'New project' }).click()
  await expect(dialog(page)).toContainText("You've used all 2 new projects this month. More on January 1.")
  await expect(dialog(page).getByRole('button', { name: 'Create project' })).toBeDisabled()
  await dialog(page).getByRole('button', { name: 'Start from AI Engineering' }).click()
  await expect(page.getByRole('button', { name: 'Project: AI engineering' })).toBeVisible()
})
