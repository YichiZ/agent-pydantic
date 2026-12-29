import { expect, test, type Page } from '@playwright/test'
import { fakeSupabase, logIn, QUIZ_QUESTION, SUGGESTIONS, type LearnPreset, LEARN_DIAGNOSTIC, LEARN_QUESTION } from './fake-supabase'

// The README's app screenshots and the landing page's tour (public/tour/*.webp, via cwebp). Skipped unless SHOTS_DIR
// names a folder: `SHOTS_DIR=/tmp/shots npx playwright test e2e/screenshots.spec.ts`.
// Add SHOTS_DARK=1 for dark mode (the tour's *-dark.webp).
const OUT = process.env.SHOTS_DIR
test.skip(!OUT, 'set SHOTS_DIR to take the screenshots')
const box = (page: Page) => page.getByRole('textbox', { name: 'Message' })
const LEARNING: LearnPreset = {
  lesson: 'LLM Fundamentals', phase: 'learning', levels: [4, 3, 1, 0],
  messages: [['user', "Let's begin."], ['assistant', LEARN_DIAGNOSTIC[0]], ['user', 'A piece of a word.'], ['assistant', LEARN_QUESTION]],
}
// The fake's clock starts here, so the chats just made are listed under Today.
test.beforeEach(({ page }) => page.clock.setFixedTime(new Date('2026-12-01T00:30:00Z')))
test.use({ viewport: { width: 1280, height: 800 }, colorScheme: process.env.SHOTS_DARK ? 'dark' : 'light' })

test('shots: chat and quiz', async ({ page }) => {
  await fakeSupabase(page, { quiz: true })
  await logIn(page)
  await page.getByRole('button', { name: 'Got it' }).click().catch(() => {})
  await box(page).fill('How do write policies differ?')
  await box(page).press('Enter')
  await expect(page.getByRole('group', { name: 'Suggested follow-ups' }).getByRole('button')).toHaveText(SUGGESTIONS)
  await page.mouse.move(0, 0)
  await page.waitForTimeout(900)
  await page.screenshot({ path: `${OUT}/chat.png` })
  await page.getByRole('button', { name: 'Quiz me on this' }).click()
  await expect(page.getByText(QUIZ_QUESTION)).toBeVisible()
  await page.mouse.move(0, 0)
  await page.waitForTimeout(900)
  await page.screenshot({ path: `${OUT}/quiz.png` })
})

test('shots: knowledge base, learn, profile', async ({ page }) => {
  await fakeSupabase(page, { learnSessions: [LEARNING] })
  await logIn(page)
  await page.getByRole('button', { name: 'Got it' }).click().catch(() => {})
  await page.goto('/app/kb')
  await expect(page.getByRole('heading', { name: 'Knowledge Base', level: 1 })).toBeVisible()
  await page.waitForTimeout(800)
  await page.screenshot({ path: `${OUT}/kb.png` })
  await page.goto('/app/learn')
  await page.getByRole('button', { name: /LLM Fundamentals/ }).click()
  await expect(page.getByText(LEARN_QUESTION)).toBeVisible()
  await page.waitForTimeout(800)
  await page.screenshot({ path: `${OUT}/learn.png` })
  await page.goto('/app/profile')
  await page.waitForTimeout(800)
  await page.screenshot({ path: `${OUT}/profile.png` })
})

test.describe('phone', () => {
  test.use({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 })

  test('shots: phone pages', async ({ page }) => {
    await fakeSupabase(page, { learnSessions: [LEARNING] })
    await logIn(page)
    await page.getByRole('button', { name: 'Got it' }).click().catch(() => {})
    await box(page).fill('How do write policies differ?')
    await box(page).press('Enter')
    await expect(page.getByRole('group', { name: 'Suggested follow-ups' })).toBeVisible()
    await page.waitForTimeout(900)
    await page.screenshot({ path: `${OUT}/phone.png` })
    for (const [path, name] of [['/app/learn', 'learn'], ['/app/kb', 'kb'], ['/app/profile', 'profile']]) {
      await page.goto(path)
      if (name === 'learn') {
        await page.getByRole('button', { name: /LLM Fundamentals/ }).click()
        await expect(page.getByText(LEARN_QUESTION)).toBeVisible()
        await page.getByRole('button', { name: /Skill map/ }).click()  // starts as one line on a phone
      }
      await page.waitForTimeout(900)
      await page.screenshot({ path: `${OUT}/${name}-phone.png` })
    }
  })
})
