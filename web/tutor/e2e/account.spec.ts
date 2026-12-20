import { expect, test, type Page } from '@playwright/test'
import { fakeSupabase, logIn, USER } from './fake-supabase'

const SHOTS = process.env.STEP7_SHOTS  // a folder: also save screenshots there
const RULE = 'Free accounts with no activity for 45 days are deleted.'

async function openSettings(page: Page) {
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await expect(page).toHaveURL('/app/settings')
}

async function shot(page: Page, name: string) {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}-${page.viewportSize()?.width}.png`, fullPage: true })
}

test('Settings and Profile state the 45-day rule', async ({ page }) => {
  await fakeSupabase(page)
  await logIn(page)
  await openSettings(page)
  await expect(page.getByRole('region', { name: 'Account' })).toContainText(RULE)
  await shot(page, 'settings')
  await page.goto('/app/profile')
  await expect(page.getByText(RULE)).toBeVisible()
  await shot(page, 'profile')
})

test('Delete my account: typing the email confirms, then the user is signed out', async ({ page }) => {
  const store = await fakeSupabase(page)
  await logIn(page)
  await openSettings(page)
  await page.getByRole('button', { name: 'Delete my account' }).click()
  const dialog = page.getByRole('dialog', { name: 'Delete your account?' })
  const confirm = dialog.getByRole('button', { name: 'Delete my account' })
  await expect(confirm).toBeDisabled()
  await dialog.getByLabel(/to confirm/).fill('someone-else@example.com')
  await expect(confirm).toBeDisabled()
  await dialog.getByLabel(/to confirm/).fill(USER.email.toUpperCase())
  await expect(confirm).toBeEnabled()
  await shot(page, 'delete-dialog')
  await confirm.click()
  const done = page.getByRole('dialog', { name: 'Your account will be deleted' })
  await expect(done).toContainText('within a day')
  expect(store.deleteRequests).toBe(1)
  await shot(page, 'delete-done')
  await done.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL('/')
})

test('Delete my account: Cancel sends nothing; a failed request says so and keeps the dialog', async ({ page }) => {
  const store = await fakeSupabase(page, { deleteAccountError: 'database is read-only' })
  await logIn(page)
  await openSettings(page)
  await page.getByRole('button', { name: 'Delete my account' }).click()
  const dialog = page.getByRole('dialog', { name: 'Delete your account?' })
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(dialog).toHaveCount(0)
  await page.getByRole('button', { name: 'Delete my account' }).click()
  await expect(dialog.getByLabel(/to confirm/)).toHaveValue('')  // a fresh start each time
  await dialog.getByLabel(/to confirm/).fill(USER.email)
  await dialog.getByRole('button', { name: 'Delete my account' }).click()
  await expect(dialog.getByRole('alert')).toHaveText("Your account wasn't deleted: database is read-only")
  expect(store.deleteRequests).toBe(0)
  await expect(page).toHaveURL('/app/settings')
})
