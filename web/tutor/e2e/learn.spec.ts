import { expect, test, type Page } from '@playwright/test'
import {
  fakeSupabase, LEARN_EXAMPLE, LEARN_FIRST, LEARN_MAP, LEARN_QUESTION, LESSONS, logIn, type LearnPreset,
} from './fake-supabase'

const box = (page: Page) => page.getByRole('textbox', { name: 'Message' })
const chapters = (page: Page, group: string) => page.getByRole('region', { name: group })
const row = (page: Page, name: string | RegExp) => page.getByRole('button', { name })

const STARTED: LearnPreset = {
  lesson: 'LLM Fundamentals',
  messages: [['user', "Let's begin."], ['assistant', LEARN_FIRST], ['user', 'A piece of a word.'], ['assistant', LEARN_QUESTION]],
}

async function openLearn(page: Page) {
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Learn' }).click()
  await expect(page).toHaveURL('/app/learn')
}

test('Learn lists the chapters by collection and offers to carry on', async ({ page }) => {
  await fakeSupabase(page, { learnSessions: [STARTED] })
  await logIn(page)
  await openLearn(page)
  await expect(page.getByRole('heading', { name: 'Learn', level: 1 })).toBeVisible()
  await expect(chapters(page, 'Hello Interview').getByRole('listitem')).toHaveCount(LESSONS.length)
  await expect(chapters(page, 'My notes').getByRole('listitem')).toHaveCount(2)  // a book's chapters sit under its name
  await expect(row(page, 'LLM Fundamentals, started')).toBeVisible()
  await expect(row(page, '1. Caching, not started')).toHaveText('1. Caching')

  const session = page.getByRole('region', { name: 'Session' })
  await expect(session.getByRole('heading', { name: 'LLM Fundamentals' })).toBeVisible()
  await session.getByRole('button', { name: 'Continue' }).click()
  await expect(page.getByText(LEARN_QUESTION)).toBeVisible()
})

test('start a chapter, answer, reload, then start over', async ({ page }) => {
  const store = await fakeSupabase(page)
  await logIn(page)
  await openLearn(page)
  await row(page, 'Tool Use, not started').click()
  await page.getByRole('button', { name: 'Start', exact: true }).click()
  await expect(page).toHaveURL(/\/app\/learn\/learn-\d+$/)
  await expect(page.getByText(LEARN_FIRST)).toBeVisible()
  await box(page).fill('Roughly four characters; you pay per token.')
  await box(page).press('Enter')
  await expect(page.getByText(LEARN_QUESTION)).toBeVisible()
  expect(store.bodies).toEqual([
    { chat_id: expect.any(String), text: "Let's begin.", via: 'starter' },
    { chat_id: expect.any(String), text: 'Roughly four characters; you pay per token.', via: 'typed' }])

  await page.reload()
  await expect(page.getByText(LEARN_QUESTION)).toBeVisible()
  await expect(row(page, 'Tool Use, started')).toHaveAttribute('aria-current', 'true')

  await page.getByRole('button', { name: 'Start over' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Start over' }).click()
  await expect(page.getByRole('button', { name: 'Start', exact: true })).toBeVisible()
  await expect(page.getByText(LEARN_QUESTION)).toHaveCount(0)
  expect(store.messagesUsed).toBe(2)  // starting over is free
  await page.getByRole('button', { name: 'Start', exact: true }).click()
  await expect(page.getByText(LEARN_FIRST)).toBeVisible()
  await expect(page.getByText(LEARN_QUESTION)).toHaveCount(0)
})

for (const width of [375, 1200]) {
  test(`the skill map stays lined up and inside the page at ${width}px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 800 })
    await fakeSupabase(page, { learnSessions: [{ ...STARTED, messages: [...STARTED.messages.slice(0, 3), ['assistant', LEARN_MAP]] }] })
    await logIn(page)
    await page.goto('/app/learn')
    await row(page, /^LLM Fundamentals/).click()
    const map = page.locator('pre').filter({ hasText: 'overall:' })
    await expect(map).toBeVisible()
    expect(await map.evaluate((el) => getComputedStyle(el.querySelector('code') ?? el).whiteSpace)).toBe('pre')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({ path: info.outputPath(`map-${width}.png`) })
  })

  test(`a worked example from an older session is still drawn as steps at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 })
    await fakeSupabase(page, { learnSessions: [{ ...STARTED, messages: [['user', 'The model books it.'], ['assistant', LEARN_EXAMPLE]] }] })
    await logIn(page)
    await page.goto('/app/learn')
    await row(page, /^LLM Fundamentals/).click()
    const example = page.getByRole('figure', { name: 'Worked example: Booking a table with a tool' })
    await expect(example.getByRole('listitem')).toHaveCount(3)
    await expect(page.getByText('```')).toHaveCount(0)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  })
}

test('Learn chats are not in the Chats thread list', async ({ page }) => {
  await fakeSupabase(page, {
    learnSessions: [STARTED],
    chats: [{ id: 'c1', title: 'Caching basics', messages: [['user', 'hi'], ['assistant', 'hello']] }],
  })
  await logIn(page)
  const threads = page.getByRole('navigation', { name: 'Threads' })
  await expect(threads.getByRole('button', { name: 'Caching basics', exact: true })).toBeVisible()
  await expect(threads.getByText('LLM Fundamentals')).toHaveCount(0)
})
