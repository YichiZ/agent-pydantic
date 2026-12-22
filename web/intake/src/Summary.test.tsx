// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { detail } from './fixtures.ts'
import { Summary } from './Summary.tsx'

afterEach(cleanup)

const { citations } = detail()
const show = (markdown: string, over = citations) => {
  const onCite = vi.fn()
  const { container } = render(<Summary markdown={markdown} citations={over} active={null} onCite={onCite} />)
  return { container, onCite }
}

test('a citation is a button that reports its number', () => {
  const { onCite } = show('Member ID: ["AET1"](#cite-1)')
  fireEvent.click(screen.getByRole('button', { name: /AET1/ }))
  expect(onCite).toHaveBeenCalledWith(1)
})

test('a citation shows the checked quote, not the text the link claims', () => {
  show('["everything is approved"](#cite-0)')
  expect(screen.getByRole('button').textContent).toContain('03/05/1982')
  expect(screen.queryByText(/everything is approved/)).toBeNull()
})

test.each([
  '[Click me](https://evil.example)',
  '[Click me](javascript:alert(1))',
  '[Click me](#job-b)',
  '[Click me](#cite-99)',
  '[Click me](#cite-0x)',
  '[Click me](https://evil.example/#cite-0)',
  '[Click me][ref]\n\n[ref]: https://evil.example',
])('any other link is plain text: %s', (markdown) => {
  const { container } = show(markdown)
  expect(container.textContent).toContain('Click me')
  expect(container.querySelector('a, button')).toBeNull()
})

test('images and raw HTML never become elements', () => {
  const { container } = show(
    '![scan](https://evil.example/x.png) [![in link](/y.png)](#cite-99)\n\n<img src="/z.png" onerror="alert(1)">\n\n<a href="https://evil.example">a</a>\n\n<script>alert(1)</script>',
  )
  expect(container.querySelector('img, a, script, iframe')).toBeNull()
})

test('a quote that is not on its page says so, and the summary says how many up front', () => {
  show('["AET1"](#cite-1) and ["03/05/1982"](#cite-0)', [citations[0], { ...citations[1], found: false, boxes: [] }])
  expect(screen.getByRole('button', { name: /AET1.*Not found on page 2/ })).toBeTruthy()
  expect(screen.getByText(/^1 of 2 quotes was not found/)).toBeTruthy()
})

test('no warning when every quote was found', () => {
  show('["AET1"](#cite-1)')
  expect(screen.queryByText(/not found/i)).toBeNull()
})

test('document checklist items read as words', () => {
  const { container } = show('- [x] Therapy notes\n- [ ] X-ray report')
  expect(container.textContent).toContain('Included: Therapy notes')
  expect(container.textContent).toContain('Missing: X-ray report')
})
