'use client'

import type { ReactNode } from 'react'

type CardVariant = 'default' | 'elevated' | 'accent'

interface CardProps {
  variant?: CardVariant
  className?: string
  children: ReactNode
  onClick?: () => void
}

/*
 * The card language of the app shell: a hairline-bordered page on paper, 20px
 * radius, no shadows (depth is tonal + hairline; shadows are for modals only).
 *  - default:  hairline border
 *  - elevated: a stronger border — kept for existing call sites; the old
 *              `shadow-lg shadow-black/20` is gone
 *  - accent:   a manuscript-red rule across the top, like a ruled chapter head
 * Clickable cards hover to the accent border (the shell's standard interaction).
 */
const variantStyles: Record<CardVariant, string> = {
  default: 'bg-v2-surface rounded-card border border-v2-border',
  elevated: 'bg-v2-surface rounded-card border border-v2-border-strong',
  accent: 'bg-v2-surface rounded-card border border-v2-border border-t-2 border-t-v2-accent',
}

export default function Card({ variant = 'default', className = '', children, onClick }: CardProps) {
  const Component = onClick ? 'button' : 'div'
  return (
    <Component
      className={`p-5 transition-colors duration-150 ${variantStyles[variant]} ${
        onClick
          ? 'w-full cursor-pointer text-left hover:border-v2-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-v2-focus focus-visible:ring-offset-2 focus-visible:ring-offset-v2-bg'
          : ''
      } ${className}`}
      onClick={onClick}
    >
      {children}
    </Component>
  )
}
