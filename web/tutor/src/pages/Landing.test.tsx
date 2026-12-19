// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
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
    const grade = screen.getByRole('tab', { name: /See what you missed/ })
    fireEvent.click(grade)
    expect(grade.getAttribute('aria-selected')).toBe('true')
    expect(screen.getByRole('tabpanel', { name: /See what you missed/ }).textContent).toContain('Partial')
  })
})
