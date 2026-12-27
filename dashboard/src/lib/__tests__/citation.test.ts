import { describe, expect, it } from 'vitest'
import { isStructured, parseCitation } from '../citation'

describe('parseCitation', () => {
  it('parses the API metadata shape (comma-joined, no parentheses)', () => {
    const c = parseCitation('Grade 9, Unit 2: Cell Structure, Mitosis, p.41')
    expect(c).toMatchObject({ grade: '9', unit: '2', page: '41', detail: 'Cell Structure · Mitosis' })
    expect(isStructured(c)).toBe(true)
  })

  it("parses the tutor's inline citation shape", () => {
    const c = parseCitation('(Grade 10, Unit 3: Biochemical Molecules, p. 77)')
    expect(c).toMatchObject({ grade: '10', unit: '3', page: '77', detail: 'Biochemical Molecules' })
  })

  it('tolerates missing parts', () => {
    const c = parseCitation('Grade 7, p.5')
    expect(c).toMatchObject({ grade: '7', page: '5' })
    expect(c.unit).toBeUndefined()
    expect(c.detail).toBeUndefined()
    expect(parseCitation('Grade 12')).toMatchObject({ grade: '12' })
  })

  it('keeps unrecognised text as detail and flags it unstructured when nothing matches', () => {
    const c = parseCitation('Teacher guide appendix')
    expect(isStructured(c)).toBe(false)
    expect(c.detail).toBe('Teacher guide appendix')
    expect(c.raw).toBe('Teacher guide appendix')
  })

  it('does not treat a topic that merely contains "Unit" or "p" as a field', () => {
    const c = parseCitation('Grade 8, Unit conversion basics, p.12')
    expect(c.unit).toBeUndefined()
    expect(c.detail).toBe('Unit conversion basics')
    expect(c.page).toBe('12')
  })

  it('uses the first occurrence when a field repeats', () => {
    expect(parseCitation('Grade 9, Grade 10, p.1').grade).toBe('9')
  })
})
