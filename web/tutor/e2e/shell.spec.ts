import { expect, test, type Page } from '@playwright/test'
import {
  fakeSupabase, LESSONS, logIn, PROJECT, PROJECT_PROMPTS, QUIZ_QUESTION, QUIZ_SECTION, STARTER_PROJECT, STARTER_PROMPTS,
} from './fake-supabase'

const box = (page: Page) => page.getByRole('textbox', { name: 'Message' })
const mainNav = (page: Page) => page.getByRole('navigation', { name: 'Main' })
const dock = (page: Page) => page.locator('section[aria-label="Docked chat"]')

test('a new user lands on Chats with 3 general and 2 project starters', async ({ page }) => {
  await fakeSupabase(page, { newUser: true })
  await logIn(page)
  await expect(page.getByRole('heading', { name: `Ask about ${STARTER_PROJECT.name}` })).toBeVisible()
  await expect(mainNav(page).getByRole('link', { name: 'Chats' })).toHaveAttribute('aria-current', 'page')
  const own = page.getByRole('group', { name: 'For this project' })
  await expect(own.getByRole('button')).toHaveText(STARTER_PROMPTS)
  for (const s of ['Quiz me on one idea', 'Summarize the key ideas, with sources', 'Explain the hardest idea simply']) {
    await expect(page.getByRole('button', { name: s })).toBeVisible()
  }
  await expect(page.getByText('100 of 100 messages left this month')).toBeVisible()
})

const notice = (page: Page) => page.getByRole('region', { name: "What's new" })

test('an existing user sees the limits notice once; Got it keeps it away after a reload', async ({ page }) => {
  await fakeSupabase(page)
  await logIn(page)
  await expect(notice(page)).toContainText('Accounts with no activity for 45 days are deleted')
  await notice(page).getByRole('button', { name: 'Got it' }).click()
  await expect(notice(page)).toHaveCount(0)
  await page.reload()
  await expect(page.getByRole('heading', { name: `Ask about ${PROJECT.name}` })).toBeVisible()
  await expect(notice(page)).toHaveCount(0)
})

test('See your usage opens the profile and dismisses the notice', async ({ page }) => {
  await fakeSupabase(page)
  await logIn(page)
  await notice(page).getByRole('link', { name: 'See your usage' }).click()
  await expect(page).toHaveURL('/app/profile')
  await expect(notice(page)).toHaveCount(0)
})

test('a new user never sees the limits notice', async ({ page }) => {
  await fakeSupabase(page, { newUser: true })
  await logIn(page)
  await expect(page.getByText('100 of 100 messages left this month')).toBeVisible()
  await expect(notice(page)).toHaveCount(0)
})

test('Knowledge Base: hide a lesson, it disappears, Restore brings it back', async ({ page }) => {
  await fakeSupabase(page)
  await logIn(page)
  await mainNav(page).getByRole('link', { name: 'Knowledge Base' }).click()
  await expect(page).toHaveURL('/app/kb')
  await expect(page.getByRole('heading', { name: 'Knowledge Base', level: 1 })).toBeVisible()
  await expect(page.getByText(`${PROJECT.name} · 11 lessons`)).toBeVisible()
  await expect(page.getByText('25 of 25 MB left · Files: 25 of 25 MB left')).toBeVisible()
  const starter = page.getByRole('region', { name: `${PROJECT.name} · Starter` })
  await expect(starter.getByRole('listitem')).toHaveCount(11)
  await expect(starter.getByRole('link', { name: 'Open lesson Introduction (new tab)' }))
    .toHaveAttribute('href', 'https://www.hellointerview.com/learn/agentic/introduction')
  await expect(page.getByRole('region', { name: 'Added by you' })).toHaveCount(0)

  await starter.getByRole('button', { name: 'Hide Tool Use' }).click()
  await expect(starter.getByText('Tool Use', { exact: true })).toHaveCount(0)
  await expect(starter.getByRole('listitem')).toHaveCount(10)
  await page.getByRole('button', { name: 'Restore starter lessons (1 hidden)' }).click()
  await expect(starter.getByText('Tool Use', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: /Restore starter lessons/ })).toHaveCount(0)

  await page.getByRole('searchbox').fill('MEMORY')
  await expect(starter.getByRole('listitem')).toHaveText([/Memory/])
  expect(LESSONS).toContain('Memory')
})

test('the docked chat on KB shares the thread with Chats, and Expand carries the draft', async ({ page }) => {
  await fakeSupabase(page, { chats: [{ id: 'c1', title: 'Caching basics', messages: [['user', 'hi'], ['assistant', 'hello there']] }] })
  await logIn(page)
  await page.getByRole('navigation', { name: 'Threads' }).getByRole('button', { name: 'Caching basics', exact: true }).click()
  await expect(page).toHaveURL('/app/chats/c1')
  await expect(page.getByText('hello there')).toBeVisible()

  await mainNav(page).getByRole('link', { name: 'Knowledge Base' }).click()
  await expect(dock(page).getByRole('button', { name: 'Thread: Caching basics' })).toBeVisible()
  await expect(dock(page).getByText('hello there')).toBeVisible()
  await box(page).fill('a half-written question')
  await dock(page).getByRole('button', { name: 'Expand' }).click()
  await expect(page).toHaveURL('/app/chats/c1')
  await expect(box(page)).toHaveValue('a half-written question')
  await expect(dock(page)).toHaveCount(0)
  await expect(mainNav(page).getByRole('link', { name: 'Chats' })).toHaveAttribute('aria-current', 'page')
})

test('Hide chats gives the conversation the width, takes the list out of reach, and outlives a reload', async ({ page }) => {
  await fakeSupabase(page, { chats: [{ id: 'c1', title: 'Caching basics' }] })
  await logIn(page)
  const list = page.getByRole('navigation', { name: 'Threads' })
  const chat = page.getByRole('region', { name: 'Chat', exact: true })
  const hide = page.getByRole('button', { name: 'Hide chats' }), show = page.getByRole('button', { name: 'Show chats' })
  await expect(list).toBeVisible()  // open at this width
  expect((await list.boundingBox())!.x).toBeGreaterThan((await box(page).boundingBox())!.x)
  await expect(hide).toHaveAttribute('aria-expanded', 'true')
  await expect(page.getByRole('button', { name: 'New chat' })).toHaveCount(1)

  await hide.click()
  await expect(show).toHaveAttribute('aria-expanded', 'false')
  await expect(show).toBeFocused()
  await expect(list).toBeHidden()
  await expect.poll(async () => { const b = (await chat.boundingBox())!; return b.x + b.width }).toBe(page.viewportSize()!.width)
  await page.reload()
  await expect(show).toBeVisible()
  await expect(list).toBeHidden()
  await expect(page.getByRole('button', { name: 'New chat' })).toBeVisible()

  await show.click()
  await page.reload()
  await expect(list.getByRole('button', { name: 'Caching basics', exact: true })).toBeVisible()
})

test('dragging the docked chat\'s left edge resizes it', async ({ page }) => {
  await fakeSupabase(page)
  await logIn(page)
  await page.goto('/app/kb')
  const before = (await dock(page).boundingBox())!
  await page.mouse.move(before.x, 400)
  await page.mouse.down()
  await page.mouse.move(before.x - 80, 400)
  await page.mouse.up()
  expect((await dock(page).boundingBox())!.width).toBe(before.width + 80)
})

test('after a reload the docked chat reopens the last thread, not a new chat', async ({ page }) => {
  await fakeSupabase(page, { chats: [
    { id: 'c1', title: 'Caching basics', messages: [['user', 'hi'], ['assistant', 'hello there']] },
    { id: 'c2', title: 'Queues', messages: [['user', 'q'], ['assistant', 'about queues']] },
  ] })
  await logIn(page)
  await page.goto('/app/kb')
  await dock(page).getByRole('button', { name: 'Thread: New chat' }).click()
  await page.getByRole('menuitem', { name: 'Queues' }).click()
  await expect(dock(page).getByText('about queues')).toBeVisible()
  await page.reload()
  await expect(dock(page).getByRole('button', { name: 'Thread: Queues' })).toBeVisible()
  await expect(dock(page).getByText('about queues')).toBeVisible()
})

test('the docked chat minimizes to a pill that shows a dot for a new reply', async ({ page }) => {
  await fakeSupabase(page)
  // Hold the reply until the chat is minimized.
  let release!: () => void
  const minimized = new Promise<void>((r) => { release = r })
  await page.route('**/functions/v1/tutor-turn', async (route) => {
    if (route.request().method() === 'POST') await minimized
    await route.fallback()
  })
  await logIn(page)
  await page.goto('/app/kb')
  await box(page).fill('What is a harness?')
  await box(page).press('Enter')
  await dock(page).getByRole('button', { name: 'Minimize' }).click()
  await expect(dock(page)).toBeHidden()
  await expect(page.getByRole('button', { name: 'Open chat: New chat' })).toBeVisible()  // titled once the reply lands
  release()
  const pill = page.getByRole('button', { name: 'Open chat: What is a harness? (new reply)' })
  await expect(pill).toBeVisible()
  await page.reload()
  await expect(page.getByRole('button', { name: /^Open chat: / })).toBeVisible()  // minimized is remembered
  await page.getByRole('button', { name: /^Open chat: / }).click()
  await expect(dock(page)).toBeVisible()
})

test('at 100 messages the limit message replaces the input, and quiz buttons still work', async ({ page }) => {
  const store = await fakeSupabase(page, {
    messagesUsed: 100,
    chats: [{
      id: 'q1', title: 'Quiz: caching', messages: [['user', 'Quiz me'], ['assistant', QUIZ_QUESTION]],
      turn_state: { mode: 'quiz_question', suggestions: [], quiz_section: QUIZ_SECTION, hint_used: false },
    }],
  })
  await logIn(page)
  await expect(page.getByText("You've used all 100 messages this month. More on January 1.")).toBeVisible()
  await expect(box(page)).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Quiz me on one idea' })).toHaveCount(0)

  await page.goto('/app/chats/q1')
  const quiz = page.getByRole('group', { name: 'Quiz actions' })
  await quiz.getByRole('button', { name: 'Hint' }).click()
  await expect(page.getByText(/^Hint: think about/)).toBeVisible()
  await expect(quiz.getByRole('button', { name: 'Hint' })).toHaveAttribute('aria-disabled', 'true')
  // The quiz look stays on the question, not the hint.
  await expect(page.getByTitle(QUIZ_SECTION)).toHaveCount(1)
  expect(store.bodies.at(-1)).toMatchObject({ button: 'hint' })
})

test('a 429 from a send shows the limit message in place of the input', async ({ page }) => {
  await fakeSupabase(page, { messagesUsed: 99 })
  await logIn(page)
  await expect(page.getByText('1 of 100 messages left this month')).toBeVisible()
  await box(page).fill('first')
  await box(page).press('Enter')
  await expect(page.getByText('0 of 100 messages left this month').or(page.getByText(/You've used all 100/))).toBeVisible()
  await expect(page.getByText("You've used all 100 messages this month. More on January 1.")).toBeVisible()
  await expect(box(page)).toHaveCount(0)
})

test('rename and delete a project from the switcher; Start from brings the starter back', async ({ page }) => {
  await fakeSupabase(page, { chats: [{ id: 'c1', title: 'Caching basics' }] })
  await logIn(page)
  await page.getByRole('button', { name: `Project: ${PROJECT.name}` }).click()
  await page.getByRole('button', { name: `More for ${PROJECT.name}` }).click()
  await page.getByRole('menuitem', { name: 'Rename' }).click()
  const rename = page.getByRole('dialog', { name: 'Rename project' })
  await rename.getByLabel('Name').fill('Caching deep dive')
  await rename.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('button', { name: 'Project: Caching deep dive' })).toBeVisible()

  await page.getByRole('button', { name: 'Project: Caching deep dive' }).click()
  await page.getByRole('button', { name: 'Start from Agentic System Design' }).click()
  await expect(page.getByRole('button', { name: `Project: ${STARTER_PROJECT.name}` })).toBeVisible()
  await expect(page.getByRole('group', { name: 'For this project' }).getByRole('button')).toHaveText(STARTER_PROMPTS)

  await page.getByRole('button', { name: `Project: ${STARTER_PROJECT.name}` }).click()
  await page.getByRole('button', { name: 'More for Caching deep dive' }).click()
  await page.getByRole('menuitem', { name: 'Delete' }).click()
  const del = page.getByRole('dialog', { name: 'Delete Caching deep dive?' })
  await expect(del).toContainText('Deletes 1 chat, 11 sources and quiz history.')
  await del.getByRole('button', { name: 'Delete project' }).click()
  await expect(del).toBeHidden()
  await page.getByRole('button', { name: `Project: ${STARTER_PROJECT.name}` }).click()
  await expect(page.getByRole('button', { name: 'More for Caching deep dive' })).toHaveCount(0)
  await expect(page.getByRole('button', { name: /^Start from/ })).toHaveText(['Start from AI Engineering'])
  expect(PROJECT_PROMPTS).toHaveLength(2)
})

test('the sidebar switch goes dark and back, and the choice outlives a reload', async ({ page }) => {
  await fakeSupabase(page)
  await logIn(page)
  const html = page.locator('html')
  await expect(html).not.toHaveClass(/dark/)
  await page.getByRole('button', { name: 'Dark mode' }).click()
  await expect(html).toHaveClass(/dark/)
  await page.reload()
  await expect(html).toHaveClass(/dark/)
  await page.getByRole('button', { name: 'Collapse sidebar' }).click()
  await page.getByRole('button', { name: 'Light mode' }).click()  // the icon rail names it too
  await expect(page.getByRole('button', { name: 'Dark mode' })).toBeVisible()
  await expect(html).not.toHaveClass(/dark/)
})

test.describe('phone', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true })

  test('the menu drawer navigates; on KB the chat opens as a full-screen sheet', async ({ page }) => {
    await fakeSupabase(page)
    await logIn(page)
    await expect(mainNav(page)).toBeHidden()
    await page.getByRole('button', { name: 'Menu' }).click()
    const drawer = page.getByRole('dialog', { name: 'Menu' })
    await drawer.getByRole('button', { name: 'Dark mode' }).click()
    await expect(drawer.getByRole('button', { name: 'Light mode' })).toBeVisible()
    await drawer.getByRole('link', { name: 'Knowledge Base' }).click()
    await expect(drawer).toBeHidden()
    await expect(page).toHaveURL('/app/kb')
    await expect(page.getByRole('heading', { name: 'Knowledge Base', level: 1 })).toBeVisible()
    await expect(box(page)).toBeHidden()
    await page.getByRole('button', { name: 'Chat' }).click()
    await expect(box(page)).toBeVisible()
    const rect = await dock(page).boundingBox()
    expect(rect).toMatchObject({ x: 0, y: 0, width: 390 })
    await dock(page).getByRole('button', { name: 'Close chat' }).click()
    await expect(box(page)).toBeHidden()
  })
})

test.describe('tablet', () => {
  test.use({ viewport: { width: 834, height: 1112 } })

  test('starts on the icon rail with the chats panel closed; the docked chat is a drawer opened by Chat', async ({ page }) => {
    await fakeSupabase(page)
    await logIn(page)
    await expect(page.getByRole('button', { name: 'Show chats' })).toBeVisible()  // the chats panel starts closed
    await expect(page.getByRole('navigation', { name: 'Threads' })).toBeHidden()
    await page.goto('/app/kb')
    await expect(mainNav(page).getByRole('link', { name: 'Knowledge Base' })).toHaveAttribute('aria-current', 'page')
    await expect(mainNav(page).getByText('Knowledge Base')).toHaveCount(0)  // rail: icons only, names for screen readers
    await expect(box(page)).toBeHidden()
    await page.getByRole('button', { name: 'Chat', exact: true }).click()
    await expect(box(page)).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(box(page)).toBeHidden()
  })
})
