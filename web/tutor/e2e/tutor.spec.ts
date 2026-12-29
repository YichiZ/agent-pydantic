import { expect, test, type Page } from '@playwright/test'
import {
  END_QUIZ_REPLY, EXP, fakeSupabase, GRADED_REPLY, HINT_REPLY, JWT, logIn, PDF_CITE, PROJECT, QUIZ_QUESTION, QUIZ_SECTION,
  STARTER_PROJECT, SUGGESTIONS, WEB_CITE,
} from './fake-supabase'

const box = (page: Page) => page.getByRole('textbox', { name: 'Message' })
const sidebar = (page: Page) => page.getByRole('navigation', { name: 'Threads' })

async function ask(page: Page, question: string) {
  await box(page).fill(question)
  await box(page).press('Enter')
}

test('landing: Log in and Join the waitlist sit top right; joining from there works', async ({ page }) => {
  await fakeSupabase(page)
  await page.goto('/')
  const header = page.getByRole('banner')
  await expect(header.getByRole('link', { name: 'Log in' })).toBeVisible()
  const signUp = header.getByRole('link', { name: 'Join the waitlist' })
  await expect(signUp).toBeVisible()
  const rect = await signUp.boundingBox()
  expect(rect!.x).toBeGreaterThan(page.viewportSize()!.width / 2)
  await signUp.click()
  await expect(page).toHaveURL('/signup')
  await expect(page.getByRole('heading', { name: 'Join the waitlist' })).toBeVisible()
  await page.getByLabel('Email').fill('new@example.com')
  await page.getByRole('button', { name: 'Join the waitlist' }).click()
  await expect(page.getByRole('status')).toContainText('You’re on the list')
})

for (const [colorScheme, src] of [['light', '/tour/chat.webp'], ['dark', '/tour/chat-dark.webp']] as const) {
  test(`landing: the tour shows the app in ${colorScheme} mode`, async ({ page }) => {
    await page.emulateMedia({ colorScheme })
    await page.goto('/')
    const shot = page.getByRole('img', { name: /^The Chats page/ })
    await shot.scrollIntoViewIfNeeded()
    await expect(shot).toHaveAttribute('src', src)
    await expect.poll(() => shot.evaluate((i: HTMLImageElement) => i.naturalWidth)).toBe(1280)
  })
}

test('an invite link asks for a password, also after a reload, then opens the app', async ({ page }) => {
  await fakeSupabase(page)
  await page.goto(`/#access_token=${JWT}&expires_at=${EXP}&expires_in=3600&refresh_token=refresh&token_type=bearer&type=invite`)
  await expect(page.getByRole('heading', { name: 'Choose a password' })).toBeVisible()
  await expect(page).not.toHaveURL(/access_token/)
  await page.reload()
  await page.getByLabel('New password').fill('my-password')
  await page.getByRole('button', { name: 'Save new password' }).click()
  await expect(page).toHaveURL(/\/app/)
  await expect(box(page)).toBeVisible()
})

test('landing: the header anchors reach Learn and the free plan', async ({ page }) => {
  await fakeSupabase(page)
  await page.goto('/')
  const nav = page.getByRole('navigation', { name: 'Sections' })
  await nav.getByRole('link', { name: 'Learn' }).click()
  await expect(page.getByRole('heading', { name: 'Learn a chapter until you can teach it.' })).toBeInViewport()
  await nav.getByRole('link', { name: 'Free plan' }).click()
  await expect(page.getByRole('heading', { name: 'Free to use' })).toBeInViewport()
})

test('signed out, /app redirects to /login', async ({ page }) => {
  await fakeSupabase(page)
  await page.goto('/app')
  await expect(page).toHaveURL('/login')
  await expect(page.getByRole('heading', { name: 'Log in to Tutor' })).toBeVisible()
})

test('logging in through the form lands on the dashboard', async ({ page }) => {
  await fakeSupabase(page)
  await logIn(page)
  await expect(page.getByRole('button', { name: `Project: ${PROJECT.name}` })).toBeVisible()
  await expect(page.getByRole('heading', { name: `Ask about ${PROJECT.name}` })).toBeVisible()
})

test('a new user with no projects lands on their seeded starter project', async ({ page }) => {
  const store = await fakeSupabase(page, { newUser: true })
  await logIn(page)
  await expect(page.getByRole('button', { name: `Project: ${STARTER_PROJECT.name}` })).toBeVisible()
  await expect(page.getByRole('heading', { name: `Ask about ${STARTER_PROJECT.name}` })).toBeVisible()
  await expect(page.getByText('Starter content is temporarily unavailable')).toHaveCount(0)
  expect(store.ensures).toBeGreaterThanOrEqual(1)
})

test('a starter question gets a cited reply in a new, selected chat', async ({ page }) => {
  await fakeSupabase(page)
  await logIn(page)
  const starter = 'Summarize the key ideas, with sources'
  await page.getByRole('button', { name: starter }).click()
  await expect(box(page)).toHaveValue(starter)
  await box(page).press('Enter')
  await expect(page.getByText('Thinking')).toBeVisible()

  const web = page.getByRole('link', { name: WEB_CITE })
  await expect(web).toHaveAttribute('title', WEB_CITE)
  await expect(web).toHaveText('High-Level Design')
  const pdf = page.getByTitle(PDF_CITE)
  await expect(pdf.getByText(PDF_CITE, { exact: true })).toBeAttached()  // screen-reader text: the full path
  await expect(pdf.locator('[aria-hidden="true"]')).toHaveText('Write policies, p. 112')
  await expect(pdf.getByText(', p. 112', { exact: true })).toBeVisible()
  await expect(page.getByText('Thinking')).toHaveCount(0)

  const row = sidebar(page).getByRole('button', { name: starter, exact: true })
  await expect(row).toHaveAttribute('aria-current', 'true')
  await expect(box(page)).toBeFocused()
})

test('a graded quiz reply shows a Partial badge instead of the bold score', async ({ page }) => {
  await fakeSupabase(page, { reply: GRADED_REPLY })
  await logIn(page)
  await ask(page, 'Quiz me on one idea')
  await expect(page.getByText('Partial 1/2')).toBeVisible()
  await expect(page.getByText('You named write-through but not its cost.')).toBeVisible()
  await expect(page.getByText('1/2 — Partial.')).toHaveCount(0)
})

test('chips lead into a quiz; Hint and End quiz work; chips come back with the next reply', async ({ page }) => {
  const store = await fakeSupabase(page, { quiz: true })
  await logIn(page)
  const chips = page.getByRole('group', { name: 'Suggested follow-ups' })
  const quiz = page.getByRole('group', { name: 'Quiz actions' })

  await ask(page, 'How do write policies differ?')
  await expect(chips.getByRole('button')).toHaveText(SUGGESTIONS)
  await chips.getByRole('button', { name: 'Quiz me on this' }).click()

  await expect(page.getByText(QUIZ_QUESTION)).toBeVisible()
  await expect(chips).toHaveCount(0)
  await expect(page.getByTitle(QUIZ_SECTION)).toBeVisible()
  await expect(box(page)).toHaveAttribute('placeholder', 'Type your answer…')

  await quiz.getByRole('button', { name: 'Hint' }).click()
  await expect(page.getByText(HINT_REPLY)).toBeVisible()
  await expect(quiz.getByRole('button', { name: 'Hint' })).toHaveAttribute('aria-disabled', 'true')
  await expect(quiz.getByRole('button', { name: 'Hint' })).toHaveAttribute('title', 'Hint already used')

  await quiz.getByRole('button', { name: 'End quiz' }).click()
  await expect(page.getByText(END_QUIZ_REPLY)).toBeVisible()
  await expect(quiz).toHaveCount(0)
  await expect(chips).toHaveCount(0)
  await expect(box(page)).toHaveAttribute('placeholder', 'Ask the tutor…')

  await ask(page, 'And write-back?')
  await expect(chips.getByRole('button')).toHaveText(SUGGESTIONS)
  expect(store.bodies.map(({ text, via, button }) => ({ text, via, button }))).toEqual([
    { text: 'How do write policies differ?', via: 'typed', button: undefined },
    { text: 'Quiz me on this', via: 'chip', button: undefined },
    { text: undefined, via: 'button', button: 'hint' },
    { text: undefined, via: 'button', button: 'end_quiz' },
    { text: 'And write-back?', via: 'typed', button: undefined },
  ])
})

test('a typed follow-up mid-quiz leaves the quiz look on the question', async ({ page }) => {
  await fakeSupabase(page, { quiz: true })
  await logIn(page)
  await ask(page, 'Quiz me on caching')
  await expect(page.getByText(QUIZ_QUESTION)).toBeVisible()
  await ask(page, 'What does write-through mean?')
  await expect(page.getByText('Put a queue in front of the agents')).toBeVisible()
  const label = page.getByTitle(QUIZ_SECTION)
  await expect(label).toHaveCount(1)
  const turn = (text: string) => page.locator('[data-slot="message-content"]').filter({ hasText: text })
  await expect(turn(QUIZ_QUESTION).getByTitle(QUIZ_SECTION)).toBeVisible()
  await page.reload()
  await sidebar(page).getByRole('button', { name: 'Quiz me on caching', exact: true }).click()
  await expect(turn(QUIZ_QUESTION).getByTitle(QUIZ_SECTION)).toBeVisible()
})

test('the quiz survives a reload', async ({ page }) => {
  await fakeSupabase(page, { quiz: true })
  await logIn(page)
  await ask(page, 'Quiz me on caching')
  await expect(page.getByText(QUIZ_QUESTION)).toBeVisible()
  await page.reload()
  await sidebar(page).getByRole('button', { name: 'Quiz me on caching', exact: true }).click()
  await expect(page.getByRole('group', { name: 'Quiz actions' })).toBeVisible()
})

test('cold start: a 503 wakes the tutor and resends once', async ({ page }) => {
  const store = await fakeSupabase(page, {
    woke: true,
    turn: (n) => (n === 1 ? { status: 503, json: { error: 'asleep' } } : undefined),
  })
  // Hold the wake that follows the 503 (call 2; call 1 is the pre-warm) until its label has been seen.
  let release!: () => void
  const seen = new Promise<void>((r) => { release = r })
  let wakes = 0
  await page.route('**/functions/v1/tutor-wake', async (route) => {
    if (route.request().method() === 'POST' && ++wakes === 2) await seen
    await route.fallback()
  })
  await logIn(page)
  await ask(page, 'What is a write-back cache?')
  await expect(page.getByText(/^Waking the tutor/)).toBeVisible()
  release()
  await expect(page.getByRole('link', { name: WEB_CITE })).toBeVisible()
  expect(store.turns).toBe(2)
})

test('a failed turn shows an error and puts the question back in the box', async ({ page }) => {
  await fakeSupabase(page, { turn: () => ({ status: 500, json: { error: 'boom' } }) })
  await logIn(page)
  const question = 'Why do caches go stale?'
  await ask(page, question)
  await expect(page.getByRole('alert')).toHaveText("The tutor didn't answer: boom, try again")
  await expect(box(page)).toHaveValue(question)
})

test('rename and delete a chat from its menu in the list', async ({ page }) => {
  await fakeSupabase(page, { chats: [{ id: 'c1', title: 'Caching basics', messages: [['user', 'hi'], ['assistant', 'hello']] }] })
  await logIn(page)
  await sidebar(page).getByRole('button', { name: 'More for Caching basics' }).click()
  await page.getByRole('menuitem', { name: 'Rename' }).click()
  const rename = page.getByRole('dialog', { name: 'Rename chat' })
  await rename.getByLabel('Title').fill('Write policies')
  await rename.getByRole('button', { name: 'Save' }).click()
  await expect(rename).toBeHidden()
  await expect(sidebar(page).getByRole('button', { name: 'Write policies', exact: true })).toBeVisible()

  await sidebar(page).getByRole('button', { name: 'More for Write policies' }).click()
  await page.getByRole('menuitem', { name: 'Delete' }).click()
  const del = page.getByRole('dialog', { name: 'Delete chat?' })
  await del.getByRole('button', { name: 'Delete' }).click()
  await expect(del).toBeHidden()
  await expect(sidebar(page).getByRole('button', { name: 'Write policies', exact: true })).toHaveCount(0)
})

test("an answer's table is a table, with its citations", async ({ page }) => {
  await fakeSupabase(page, { reply: `Compare:\n\n| Policy | Source |\n|---|---|\n| Write-through | [${PDF_CITE}] |` })
  await logIn(page)
  await ask(page, 'Compare the policies')
  await expect(page.getByRole('columnheader')).toHaveText(['Policy', 'Source'])
  await expect(page.getByRole('cell', { name: 'Write-through' })).toBeVisible()
  await expect(page.getByRole('cell').getByTitle(PDF_CITE)).toBeVisible()
})

test.describe('phone', () => {
  test.use({ viewport: { width: 375, height: 812 }, hasTouch: true, isMobile: true })

  test('the chat list is a drawer that closes on picking a chat', async ({ page }) => {
    await fakeSupabase(page, { chats: [{ id: 'c1', title: 'Caching basics', messages: [['user', 'hi'], ['assistant', 'hello there']] }] })
    await logIn(page)
    await expect(page.getByRole('heading', { name: `Ask about ${PROJECT.name}` })).toBeVisible()
    await expect(sidebar(page)).toBeHidden()
    await page.getByRole('button', { name: 'Chats' }).click()
    const drawer = page.getByRole('dialog', { name: 'Chats' })
    // It comes from the right: once in, its right edge is the screen's.
    await expect.poll(async () => { const b = await drawer.boundingBox(); return b && b.x > 0 && Math.round(b.x + b.width) }).toBe(375)
    await drawer.getByRole('button', { name: 'Caching basics', exact: true }).click()
    await expect(drawer).toBeHidden()
    await expect(page.getByText('hello there')).toBeVisible()
  })
})

test('signing out from Profile returns to the landing page', async ({ page }) => {
  await fakeSupabase(page)
  await logIn(page)
  await page.getByRole('link', { name: /^Profile/ }).click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page).toHaveURL('/')
  await expect(page.getByRole('banner').getByRole('link', { name: 'Log in' })).toBeVisible()
})
