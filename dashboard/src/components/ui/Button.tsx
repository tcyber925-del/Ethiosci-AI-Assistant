'use client'

import { forwardRef, type ButtonHTMLAttributes } from 'react'

type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger'
type ButtonSize = 'sm' | 'md' | 'lg'

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant
  size?: ButtonSize
  loading?: boolean
}

/*
 * Token-based (see globals.css / DESIGN-dashboard.md):
 *  - primary: white on manuscript red (6.0:1; 8.3:1 on hover). Ink on this red is
 *    only 3.1:1, which is why `--v2-on-accent` exists.
 *  - secondary uses `border-strong` (4.1:1) — the hairline `--v2-border` is 1.26:1
 *    and may never be the only cue for an interactive control (WCAG 1.4.11).
 *  - focus is an ink ring with a paper offset, so it reads on every fill.
 *  - hover is a color change only: no lift, no shadow.
 */
const variantStyles: Record<ButtonVariant, string> = {
  primary: 'bg-v2-accent text-v2-on-accent hover:bg-v2-accent-hover',
  secondary:
    'border border-v2-border-strong bg-v2-surface text-v2-text-primary hover:border-v2-accent hover:text-v2-accent-hover',
  ghost: 'text-v2-text-secondary hover:bg-card-hover hover:text-v2-text-primary',
  danger: 'bg-v2-error text-v2-on-accent hover:bg-v2-error/90',
}

/* md and lg meet the 44px touch target; sm is for dense desktop toolbars. */
const sizeStyles: Record<ButtonSize, string> = {
  sm: 'min-h-9 px-3 text-xs',
  md: 'min-h-11 px-4 text-sm',
  lg: 'min-h-12 px-6 text-sm',
}

const Button = forwardRef<HTMLButtonElement, ButtonProps>(
  ({ variant = 'primary', size = 'md', loading, disabled, className = '', children, ...props }, ref) => {
    return (
      <button
        ref={ref}
        type="button"
        disabled={disabled || loading}
        aria-busy={loading || undefined}
        className={`inline-flex items-center justify-center gap-2 rounded-xl font-semibold transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-v2-focus focus-visible:ring-offset-2 focus-visible:ring-offset-v2-bg disabled:cursor-not-allowed disabled:opacity-50 ${variantStyles[variant]} ${sizeStyles[size]} ${className}`}
        {...props}
      >
        {loading && (
          <svg className="h-4 w-4 animate-spin" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
            <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
          </svg>
        )}
        {children}
      </button>
    )
  }
)

Button.displayName = 'Button'

export default Button
