'use client'

import React from 'react'
import { getDriverColor, getDriverName } from '../../lib/teamData'
import DriverAvatar from './DriverAvatar'

type DriverBadgeProps = {
  code: string
  year?: number
  showName?: boolean
  size?: 'sm' | 'md' | 'lg'
  variant?: 'badge' | 'chip' | 'pill'
  className?: string
}

const FALLBACK_COLOR = '#9aa4b2'
const LIGHT_TEXT = '#e4e4e7'

/** Navy and black team colors are unreadable as text on the dark theme. */
function readableTextColor(hex: string): string {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16))
  return 0.299 * r + 0.587 * g + 0.114 * b < 60 ? LIGHT_TEXT : hex
}

export default function DriverBadge({
  code,
  year,
  showName = false,
  size = 'md',
  variant = 'badge',
  className = '',
}: DriverBadgeProps) {
  const color = getDriverColor(code, year) ?? FALLBACK_COLOR
  const driverName = showName ? getDriverName(code) : null
  const normalizedCode = code.toUpperCase()

  const sizeClasses = {
    sm: 'px-2 py-0.5 text-xs',
    md: 'px-2.5 py-1 text-sm',
    lg: 'px-3 py-1.5 text-base',
  }

  const photoSizes = { sm: 20, md: 24, lg: 30 }

  const variantClasses = {
    badge: 'rounded-md',
    chip: 'rounded-full',
    pill: 'rounded-full px-4',
  }

  const baseClasses = `inline-flex items-center justify-center gap-1.5 whitespace-nowrap font-medium transition-colors ${sizeClasses[size]} ${variantClasses[variant]} ${className}`

  return (
    <span
      className={baseClasses}
      style={{
        backgroundColor: `${color}20`,
        color: readableTextColor(color),
        border: `1px solid ${color}40`,
      }}
      title={driverName || normalizedCode}
    >
      <DriverAvatar code={normalizedCode} year={year} size={photoSizes[size]} />
      {normalizedCode}
      {showName && driverName && (
        <span className="opacity-80">{driverName}</span>
      )}
    </span>
  )
}
