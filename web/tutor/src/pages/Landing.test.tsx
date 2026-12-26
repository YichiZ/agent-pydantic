// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { Landing } from './Landing'

afterEach(cleanup)

const hrefs = (name: string) => screen.getAllByRole('link', { name }).map((a) => a.getAttribute('href'))

describe('Landing', () => {
  it('sends Log in to /login and Sign up to /signup', () => {
    render(<Landing />)
    expect(hrefs('Log in').length).toBeGreaterThan(0)
    expect(new Set(hrefs('Log in'))).toEqual(new Set(['/login']))
    expect(new Set(hrefs('Sign up'))).toEqual(new Set(['/signup']))
  })

  it('sends the main call to action to /signup', () => {
    render(<Landing />)
    expect(new Set(hrefs('Create your account'))).toEqual(new Set(['/signup']))
  })

  it('swaps the how-it-works preview when a step is picked', () => {
    render(<Landing />)
    expect(screen.getByRole('tabpanel', { name: /Make a project/ }).textContent).toContain('Agentic System Design')
    const quiz = screen.getByRole('tab', { name: /Get quizzed/ })
    fireEvent.click(quiz)
    expect(quiz.getAttribute('aria-selected')).toBe('true')
    const panel = screen.getByRole('tabpanel', { name: /Get quizzed/ }).textContent
    expect(panel).toContain('End quiz')
    expect(panel).toContain('Partial 1/2')
  })

  it('shows Learn with a skill map, and the free plan limits', () => {
    render(<Landing />)
    expect(screen.getByRole('region', { name: 'Skill map' })).toBeTruthy()
    for (const limit of ['100 messages a month', '2 new projects a month', '25 MB knowledge base', '25 MB of files']) {
      expect(screen.getByText(limit)).toBeTruthy()
    }
    expect(screen.getByText(/45 days/)).toBeTruthy()
  })

  it("links each suggested post to its author's own site", () => {
    render(<Landing />)
    const posts = within(screen.getByRole('region', { name: /posts you bookmarked/ })).getAllByRole('link')
    expect(posts.map((a) => new URL(a.getAttribute('href')!).host)).toEqual(
      ['www.anthropic.com', 'hamel.dev', 'eugeneyan.com', 'lilianweng.github.io'])
  })

  it('the tour shows one app page at a time', () => {
    render(<Landing />)
    const tour = screen.getByRole('group', { name: 'App pages' })
    const learn = within(tour).getByRole('button', { name: 'Learn' })
    expect(within(tour).getByRole('button', { name: 'Chats' }).getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(learn)
    expect(learn.getAttribute('aria-pressed')).toBe('true')
    expect(screen.getByRole('img', { name: /The Learn page/ }).getAttribute('src')).toBe('/tour/learn.webp')
    expect(screen.queryByRole('img', { name: /The Chats page/ })).toBeNull()  // hidden ones are out of the tree
  })
})
