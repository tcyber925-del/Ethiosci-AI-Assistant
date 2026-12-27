'use client'

import { BookOpen } from 'lucide-react'
import { useTranslations } from 'next-intl'
import { isStructured, parseCitation } from '@/lib/citation'
import { subjectClasses } from './subjects'

interface CitationProps {
  /** The source string exactly as the API returns it. */
  raw: string
  /** Subject key (`biology`, …) — colors the spine. Unknown → neutral accent. */
  subject?: string | null
  /** When provided the chip becomes a button (e.g. to open the textbook excerpt). */
  onSelect?: () => void
  className?: string
}

/**
 * The "book spine" citation chip — EthioSci's differentiator made visible.
 *
 *   ▌ 📖 Grade 9 · Unit 2 · p. 41  Cell Structure · Mitosis
 *
 * A subject-colored spine, the structured location in ink (17:1 on paper), and
 * the unit title / topic in secondary text. Replaces the old `text-xs` accent
 * pill, whose accent-on-tint text measured 2.4:1.
 */
export function Citation({ raw, subject, onSelect, className = '' }: CitationProps) {
  const t = useTranslations('citation')
  const parsed = parseCitation(raw)
  const s = subjectClasses(subject)

  const where = [
    parsed.grade && `${t('grade')} ${parsed.grade}`,
    parsed.unit && `${t('unit')} ${parsed.unit}`,
    parsed.page && `${t('page')} ${parsed.page}`,
  ].filter(Boolean) as string[]

  const body = (
    <>
      <span aria-hidden="true" className={`w-1.5 shrink-0 ${s.spine}`} />
      <span className="flex min-w-0 items-center gap-1.5 px-2.5 py-1.5">
        <BookOpen aria-hidden="true" className={`h-3.5 w-3.5 shrink-0 ${s.text}`} />
        {isStructured(parsed) ? (
          <>
            <span className="shrink-0 font-semibold text-v2-text-primary">{where.join(' · ')}</span>
            {parsed.detail && (
              <span className="truncate text-v2-text-secondary">{parsed.detail}</span>
            )}
          </>
        ) : (
          <span className="truncate text-v2-text-primary">{raw}</span>
        )}
      </span>
    </>
  )

  const base = `inline-flex max-w-full items-stretch overflow-hidden rounded-lg border border-v2-border bg-v2-surface text-left text-xs ${className}`

  if (onSelect) {
    return (
      <button
        type="button"
        onClick={onSelect}
        className={`${base} cursor-pointer transition-colors duration-150 hover:border-v2-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-v2-focus focus-visible:ring-offset-2 focus-visible:ring-offset-v2-bg`}
      >
        {body}
      </button>
    )
  }
  return <span className={base}>{body}</span>
}

export default Citation
