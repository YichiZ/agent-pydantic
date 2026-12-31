import { expect, test, type Page } from '@playwright/test'
import { LEARN_EXAMPLE,
  fakeSupabase, LEARN_DIAGNOSTIC, LEARN_EASIER, LEARN_HINT, LEARN_QUESTION, LESSONS, logIn, type LearnPreset,
} from './fake-supabase'

const box = (page: Page) => page.getByRole('textbox', { name: 'Message' })
const chapters = (page: Page, group: string) => page.getByRole('region', { name: group })
const row = (page: Page, name: string | RegExp) => page.getByRole('button', { name })
const skillMap = (page: Page) => page.getByRole('region', { name: 'Skill map' }).first()
const round = (page: Page) => page.getByRole('region', { name: 'Round' })
const actions = (page: Page) => page.getByRole('group', { name: 'Learn actions' })

const LEARNING: LearnPreset = {
  lesson: 'LLM Fundamentals', phase: 'learning', levels: [3, 2, 1, 0],
  messages: [['user', "Let's begin."], ['assistant', LEARN_DIAGNOSTIC[0]], ['user', 'A piece of a word.'], ['assistant', LEARN_QUESTION]],
}
const MASTERED: LearnPreset = {
  lesson: 'Introduction', phase: 'mastered', levels: [5, 4, 4, 4],
  messages: [['user', "Let's begin."], ['assistant', LEARN_DIAGNOSTIC[0]], ['user', 'Tokens.'], ['assistant', 'Mastered. Well argued.']],
}

async function openLearn(page: Page) {
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Learn' }).click()
  await expect(page).toHaveURL('/app/learn')
}

test('Learn lists the chapters by collection with progress, mastered and not-started rows', async ({ page }) => {
  await fakeSupabase(page, { learnSessions: [LEARNING, MASTERED] })
  await logIn(page)
  await openLearn(page)
  await expect(page.getByRole('heading', { name: 'Learn', level: 1 })).toBeVisible()
  await expect(chapters(page, 'Hello Interview').getByRole('listitem')).toHaveCount(LESSONS.length)
  await expect(chapters(page, 'My notes').getByRole('listitem')).toHaveCount(2)  // a book's chapters sit under its name
  await expect(row(page, 'Introduction, mastered')).toBeVisible()
  await expect(row(page, 'LLM Fundamentals, 38% to goal')).toBeVisible()  // (3+2+1+0) / (4 × 4)
  await expect(row(page, 'Tool Use, not started')).toBeVisible()
  await expect(row(page, '1. Caching, not started')).toHaveText('1. Caching')

  // Beside the list: the unfinished session, one click away.
  const session = page.getByRole('region', { name: 'Session' })
  await expect(session.getByRole('heading', { name: 'LLM Fundamentals' })).toBeVisible()
  await expect(session).toContainText('38% to goal')
  await session.getByRole('button', { name: 'Continue' }).click()
  await expect(page.getByText(LEARN_QUESTION)).toBeVisible()
})

test('start a chapter: goal, Start, a diagnostic question with buttons and a skill map; resumes after a reload', async ({ page }) => {
  const store = await fakeSupabase(page)
  await logIn(page)
  await openLearn(page)
  await row(page, 'Tool Use, not started').click()
  await expect(page.getByRole('heading', { name: 'Tool Use' }).first()).toBeVisible()
  await expect(page.getByRole('radio', { name: /Solid/ })).toBeChecked()
  await page.getByRole('radio', { name: /Full mastery/ }).check()
  await page.getByRole('button', { name: 'Start', exact: true }).click()

  await expect(page).toHaveURL(/\/app\/learn\/learn-\d+$/)
  await expect(page.getByText(LEARN_DIAGNOSTIC[0])).toBeVisible()
  await expect(actions(page).getByRole('button')).toHaveText(["I don't know", 'Hint', 'Just tell me', ''])
  await expect(round(page)).toContainText('Question 1 of 5')
  await expect(skillMap(page).getByRole('listitem')).toHaveCount(4)
  await expect(skillMap(page).getByRole('img', { name: 'Sampling: not placed yet' })).toBeVisible()
  expect(store.bodies[0]).toEqual({ chat_id: expect.any(String), text: "Let's begin.", via: 'starter' })

  await box(page).fill('Roughly four characters; you pay per token.')
  await box(page).press('Enter')
  await expect(page.getByText(LEARN_DIAGNOSTIC[1])).toBeVisible()
  await expect(round(page)).toContainText('Question 2 of 5')
  await expect(skillMap(page).getByRole('img', { name: 'Tokens and context: level 2 of 5, can follow along' })).toBeVisible()
  await expect(row(page, /^Tool Use, \d+% to goal$/)).toBeVisible()

  await page.reload()
  await expect(page.getByText(LEARN_DIAGNOSTIC[1])).toBeVisible()
  await expect(round(page)).toContainText('Question 2 of 5')
  await expect(actions(page)).toBeVisible()
  await expect(row(page, 'Tool Use, 10% to goal')).toHaveAttribute('aria-current', 'true')  // 2 / (4 × 5)
})

test('Hint once per question, I don\'t know, and Start over back to the Start state', async ({ page }) => {
  const store = await fakeSupabase(page, { learnSessions: [LEARNING] })
  await logIn(page)
  await openLearn(page)
  await row(page, /^LLM Fundamentals/).click()
  await expect(page.getByText(LEARN_QUESTION)).toBeVisible()
  await expect(round(page)).toContainText('Round 1 · Closing your gaps')
  await expect(skillMap(page)).toContainText('38%')

  await actions(page).getByRole('button', { name: 'Hint' }).click()
  await expect(page.getByText(LEARN_HINT)).toBeVisible()
  await expect(actions(page).getByRole('button', { name: 'Hint' })).toHaveAttribute('aria-disabled', 'true')
  await actions(page).getByRole('button', { name: "I don't know" }).click()
  await expect(page.getByText("I don't know.")).toBeVisible()
  await expect(actions(page).getByRole('button', { name: 'Hint' })).not.toHaveAttribute('aria-disabled')
  expect(store.bodies.map((b) => b.button)).toEqual(['hint', 'idk'])

  await actions(page).getByRole('button', { name: 'More Learn actions' }).click()
  await page.getByRole('menuitem', { name: 'Start over…' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Start over' }).click()
  await expect(page.getByRole('button', { name: 'Start', exact: true })).toBeVisible()
  await expect(page.getByText('Goal: Solid (4/5)')).toBeVisible()
  await expect(page.getByText(LEARN_QUESTION)).toHaveCount(0)
  await page.getByRole('button', { name: 'Start', exact: true }).click()
  await expect(page.getByText(LEARN_DIAGNOSTIC[0])).toBeVisible()
  await expect(round(page)).toContainText('Question 1 of 5')
})

test('a mastered chapter: no input, and Review brings it back', async ({ page }) => {
  await fakeSupabase(page, { learnSessions: [MASTERED] })
  await logIn(page)
  await openLearn(page)
  await row(page, 'Introduction, mastered').click()
  const note = page.getByRole('status').filter({ hasText: 'Mastered.' })
  await expect(note).toBeVisible()
  await expect(box(page)).toHaveCount(0)
  await expect(skillMap(page)).toContainText('100%')

  await note.getByRole('button', { name: 'Review this chapter' }).click()
  await expect(page.getByText(LEARN_QUESTION)).toBeVisible()
  await expect(box(page)).toBeVisible()
  await expect(note).toHaveCount(0)

})

for (const width of [375, 1200]) {
  test(`a session lists its open gaps under their subskill at ${width}px, and hides them during the opening`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 800 })
    const gaps = [[], ['Expects the same answer every time at temperature 0'], [], ['Thinks the model remembers earlier chats']]
    await fakeSupabase(page, { learnSessions: [{ ...LEARNING, gaps }, { ...LEARNING, lesson: 'Introduction', phase: 'diagnostic', gaps }] })
    await logIn(page)
    await page.goto('/app/learn')
    await row(page, /^LLM Fundamentals/).click()
    const toggle = skillMap(page).getByRole('button', { name: /Skill map/ })
    if (await toggle.getAttribute('aria-expanded') === 'false') await toggle.click()
    await expect(skillMap(page).getByRole('list', { name: 'Gaps in Sampling' })).toHaveText(gaps[1][0])
    await expect(skillMap(page).getByRole('list', { name: /^Gaps in/ })).toHaveCount(2)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({ path: info.outputPath(`gaps-${width}.png`) })

    await page.goto('/app/learn')
    await row(page, /^Introduction/).click()
    await expect(round(page)).toContainText('Question 4 of 5')
    await expect(skillMap(page).getByRole('list', { name: /^Gaps in/ })).toHaveCount(0)
  })
}

for (const width of [375, 1200]) {
  test(`a finished round opens its saved review, then the next round goes on at ${width}px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 800 })
    const results = [...Array<string>(7).fill('correct'), 'partial', 'wrong', 'wrong']
    const store = await fakeSupabase(page, { learnSessions: [{ ...LEARNING, results }] })
    await logIn(page)
    await page.goto('/app/learn')
    await row(page, /^LLM Fundamentals/).click()
    const review = page.getByRole('region', { name: 'Round 1 review' })
    await expect(review.getByRole('heading', { name: 'You got 7 of 10 right' })).toBeVisible()
    await expect(review).toContainText('7 right, 1 partly right, 2 missed')
    await expect(review.getByRole('article')).toHaveCount(10)
    const missed = review.getByRole('article').nth(8)
    await expect(missed).toContainText("I don't know.")
    await expect(missed).toContainText('The real answer 9.')
    await expect(missed).toContainText('You left out why it happens.')
    await expect(missed.locator('[data-cite]')).toHaveCount(1)
    expect(store.bodies.filter((b) => b.button === 'round_review')).toHaveLength(1)
    expect(store.messagesUsed).toBe(0)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({ path: info.outputPath(`review-${width}.png`) })

    await review.getByRole('button', { name: 'Continue' }).click()
    await expect(round(page)).toContainText('Question 1 of 5')
    await box(page).fill('The window is full, so the oldest turns are cut.')
    await box(page).press('Enter')
    await expect(round(page)).toContainText('Question 2 of 5')
    await expect(round(page).getByRole('progressbar', { name: 'Round 2' })).toHaveAttribute('aria-valuenow', '1')

    await page.reload()
    await expect(round(page)).toContainText('Round 1: 7 of 10 right.')
    await round(page).getByRole('button', { name: 'See the review' }).click()
    await expect(review.getByRole('article')).toHaveCount(10)
    expect(store.bodies.filter((b) => b.button === 'round_review')).toHaveLength(1)
  })
}

test('a missed question gets a second try outside the count, the score and the finished round', async ({ page }) => {
  const results = ['correct', 'wrong', 'correct', 'correct', 'correct']
  const messages = results.flatMap((_, i): ['user' | 'assistant', string][] =>
    [['user', i ? `My answer ${i}` : "Let's begin."], ['assistant', `Okay.\n\nWhat is idea ${i + 1}?`]])
  const store = await fakeSupabase(page, { learnSessions: [{ ...LEARNING, results, retries: [2], round_ends: [],
    messages: [...messages, ['user', 'My answer 5'], ['assistant', LEARN_QUESTION]] }] })
  await logIn(page)
  await page.goto('/app/learn')
  await row(page, /^LLM Fundamentals/).click()
  await expect(round(page)).toContainText('Question 5 of 5')
  await expect(round(page)).not.toContainText('Second try')

  await actions(page).getByRole('button', { name: "I don't know" }).click()
  await expect(page.getByText(LEARN_EASIER)).toBeVisible()
  await expect(round(page)).toContainText('Question 5 of 5 · Second try')
  await page.getByRole('button', { name: 'Your answers' }).click()
  const history = page.getByRole('region', { name: 'Your answers' })
  await expect(history).toContainText('5 answered so far')
  await expect(history.getByRole('article').nth(2)).toContainText('Second try at question 2')
  await expect(history.getByRole('article').nth(3)).toContainText('3. What is idea 4?')
  await history.getByRole('button', { name: 'Back to the chapter' }).click()

  await box(page).fill('About forty.')
  await box(page).press('Enter')
  const review = page.getByRole('region', { name: 'Round 1 review' })
  await expect(review.getByRole('heading', { name: 'You got 3 of 5 right' })).toBeVisible()
  await expect(review.getByRole('article')).toHaveCount(5)
  expect(store.bodies.map((b) => b.button)).toEqual(['idk', undefined, 'round_review'])
  await review.getByRole('button', { name: 'Continue' }).click()
  await expect(round(page)).toContainText('Round 1: 3 of 5 right.')
  await expect(round(page)).toContainText('Question 1 of 5')
})

test('a round open since rounds had ten questions never shows a sixth of five', async ({ page }) => {
  await fakeSupabase(page, { learnSessions: [{ ...LEARNING, results: Array<string>(8).fill('correct') }] })
  await logIn(page)
  await page.goto('/app/learn')
  await row(page, /^LLM Fundamentals/).click()
  await expect(round(page)).toContainText('Round 1 · Closing your gaps')
  await expect(round(page)).toContainText('Question 5 of 5')
})

test('a review that fails keeps the score and can be tried again', async ({ page }) => {
  await fakeSupabase(page, { learnSessions: [{ ...LEARNING, results: Array<string>(10).fill('partial') }] })
  let fail = true
  await page.route('**/functions/v1/tutor-turn', (route) => fail
    ? route.fulfill({ status: 502, json: { error: 'the model did not answer' }, headers: { 'access-control-allow-origin': '*' } })
    : route.fallback())
  await logIn(page)
  await page.goto('/app/learn')
  await row(page, /^LLM Fundamentals/).click()
  await expect(page.getByRole('heading', { name: 'You got 0 of 10 right' })).toBeVisible()
  await expect(page.getByRole('alert')).toContainText('the model did not answer')
  fail = false
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByRole('article')).toHaveCount(10)
})

for (const width of [375, 1200]) {
  test(`a worked example is drawn as steps above its question at ${width}px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 1000 })
    await fakeSupabase(page, { learnSessions: [{ ...LEARNING, messages: [['user', 'The model books it.'], ['assistant', LEARN_EXAMPLE]] }] })
    await logIn(page)
    await page.goto('/app/learn')
    await row(page, /^LLM Fundamentals/).click()
    const example = page.getByRole('figure', { name: 'Worked example: Booking a table with a tool' })
    await expect(example.getByRole('listitem')).toHaveCount(3)
    await expect(example.getByRole('listitem').nth(1)).toContainText('checks the request and runs the tool.')
    await expect(example.locator('[data-cite]')).toHaveCount(1)
    await expect(page.getByText('```')).toHaveCount(0)
    await expect(page.getByText('What happens between the request and the reply?')).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.getByRole('button', { name: 'Got it' }).click()
    await example.scrollIntoViewIfNeeded()
    await page.screenshot({ path: info.outputPath(`example-${width}.png`) })
  })
}

for (const width of [375, 1200]) {
  test(`Your answers lists every answer and keeps a half-typed one at ${width}px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 800 })
    const results = [...Array<string>(8).fill('correct'), 'partial', 'wrong', 'partial']
    const messages = results.flatMap((_, i): ['user' | 'assistant', string][] =>
      [['user', i ? `My answer ${i}` : "Let's begin."], ['assistant', `Okay.\n\nWhat is idea ${i + 1}?`]])
    await fakeSupabase(page, { learnSessions: [{ ...LEARNING, results, messages: [...messages, ['user', 'My answer 11'], ['assistant', 'Not quite. Why?']] }] })
    await logIn(page)
    await page.goto('/app/learn')
    await row(page, /^LLM Fundamentals/).click()
    await box(page).fill('Half an answer')
    await page.getByRole('button', { name: 'Your answers' }).click()
    const history = page.getByRole('region', { name: 'Your answers' })
    await expect(history.getByRole('article')).toHaveCount(11)
    await expect(history.getByRole('article').first()).toContainText('What is idea 11?')  // the latest round comes first
    await expect(history.getByRole('article').first()).toContainText('Partly right')
    await expect(history).toContainText('8 of 10 right')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({ path: info.outputPath(`history-${width}.png`) })
    await history.getByRole('button', { name: 'Back to the chapter' }).click()
    await expect(box(page)).toHaveValue('Half an answer')

    await page.reload()
    await page.getByRole('button', { name: 'Your answers' }).click()
    await expect(history.getByRole('article')).toHaveCount(11)
  })
}

test('Next chapter from a mastered chapter opens the next one in the list', async ({ page }) => {
  await fakeSupabase(page, { learnSessions: [MASTERED] })
  await logIn(page)
  await openLearn(page)
  await row(page, 'Introduction, mastered').click()
  await page.getByRole('button', { name: 'Next chapter' }).click()
  await expect(page).toHaveURL('/app/learn')
  await expect(page.getByRole('heading', { name: 'LLM Fundamentals' }).first()).toBeVisible()
  await expect(page.getByRole('radio', { name: /Solid/ })).toBeChecked()
})

test('Learn chats are not in the Chats thread list', async ({ page }) => {
  await fakeSupabase(page, {
    learnSessions: [LEARNING],
    chats: [{ id: 'c1', title: 'Caching basics', messages: [['user', 'hi'], ['assistant', 'hello']] }],
  })
  await logIn(page)
  const threads = page.getByRole('navigation', { name: 'Threads' })
  await expect(threads.getByRole('button', { name: 'Caching basics', exact: true })).toBeVisible()
  await expect(threads.getByText('LLM Fundamentals')).toHaveCount(0)
})
