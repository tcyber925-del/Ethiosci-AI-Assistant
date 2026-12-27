import { fireEvent, render, screen } from '@testing-library/react'
import { NextIntlClientProvider } from 'next-intl'
import { describe, expect, it, vi } from 'vitest'
import { Citation } from '../Citation'
import { SubjectTag } from '../SubjectTag'

const messages = {
  citation: { grade: 'Grade', unit: 'Unit', page: 'p.' },
  subjectgrade: { subject_biology: 'Biology', subject_physics: 'Physics' },
}

const wrap = (ui: React.ReactNode) => (
  <NextIntlClientProvider locale="en" messages={messages}>
    {ui}
  </NextIntlClientProvider>
)

describe('Citation', () => {
  it('renders the structured location and the unit/topic detail', () => {
    render(wrap(<Citation raw="Grade 9, Unit 2: Cell Structure, p.41" subject="biology" />))
    expect(screen.getByText('Grade 9 · Unit 2 · p. 41')).toBeInTheDocument()
    expect(screen.getByText('Cell Structure')).toBeInTheDocument()
  })

  it('falls back to the raw string when nothing can be parsed', () => {
    render(wrap(<Citation raw="Teacher guide appendix" />))
    expect(screen.getByText('Teacher guide appendix')).toBeInTheDocument()
  })

  it('is a plain span (not focusable) without onSelect', () => {
    render(wrap(<Citation raw="Grade 9, p.1" />))
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('becomes a button when onSelect is provided', () => {
    const onSelect = vi.fn()
    render(wrap(<Citation raw="Grade 9, Unit 2, p.41" onSelect={onSelect} />))
    fireEvent.click(screen.getByRole('button'))
    expect(onSelect).toHaveBeenCalledTimes(1)
  })

  it('colors the spine by subject and uses the neutral accent for unknown subjects', () => {
    const { container, rerender } = render(wrap(<Citation raw="Grade 9, p.1" subject="physics" />))
    expect(container.querySelector('.bg-v2-phys')).not.toBeNull()
    rerender(wrap(<Citation raw="Grade 9, p.1" subject="astronomy" />))
    expect(container.querySelector('.bg-v2-accent')).not.toBeNull()
  })
})

describe('SubjectTag', () => {
  it('shows the translated subject name with its color', () => {
    const { container } = render(wrap(<SubjectTag subject="Biology" />))
    expect(screen.getByText('Biology')).toBeInTheDocument()
    expect(container.querySelector('.text-v2-bio')).not.toBeNull()
  })

  it('shows the raw value for an unknown subject', () => {
    render(wrap(<SubjectTag subject="geology" />))
    expect(screen.getByText('geology')).toBeInTheDocument()
  })
})
