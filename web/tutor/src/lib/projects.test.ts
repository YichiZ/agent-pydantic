import { describe, expect, it } from 'vitest'
import { checkName, deleteSummary, templateName } from './projects'

describe('projects', () => {
  it('checks a project name is 1 to 80 characters', () => {
    expect(checkName('  Caching  ')).toBe('Caching')
    expect(() => checkName('   ')).toThrow('Name is empty')
    expect(checkName('x'.repeat(80))).toHaveLength(80)
    expect(() => checkName('x'.repeat(81))).toThrow('longer than 80')
  })

  it('names what a delete takes', () => {
    expect(deleteSummary({ chats: 4, sources: 13 })).toBe('Deletes 4 chats, 13 sources and quiz history.')
    expect(deleteSummary({ chats: 1, sources: 1 })).toBe('Deletes 1 chat, 1 source and quiz history.')
  })

  it('names templates by slug', () => {
    expect(templateName('ai-engineering')).toBe('AI Engineering')
    expect(templateName('data-systems')).toBe('Data Systems')
  })
})
