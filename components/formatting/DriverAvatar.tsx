'use client'

import React, { useState } from 'react'
import { User } from 'lucide-react'
import { getDriverColor, getDriverPhotoPath } from '../../lib/seasonMetadata'

const FALLBACK_COLOR = '#9aa4b2'

type DriverAvatarProps = {
  code: string
  year?: number
  /** Diameter in pixels. */
  size?: number
  className?: string
}

/**
 * Round driver photo ringed in the team color. Always shown next to the driver's name or
 * code, so it is hidden from screen readers. Drivers without a photo get a plain silhouette.
 */
export default function DriverAvatar({ code, year, size = 24, className = '' }: DriverAvatarProps) {
  const photo = getDriverPhotoPath(code)
  const [failedPhoto, setFailedPhoto] = useState<string | null>(null)

  return (
    <span
      className={`inline-flex shrink-0 items-center justify-center overflow-hidden rounded-full bg-gray-800 ${className}`}
      style={{
        width: size,
        height: size,
        border: `${size >= 40 ? 2 : 1}px solid ${getDriverColor(code, year) ?? FALLBACK_COLOR}`,
      }}
      aria-hidden="true"
    >
      {photo && photo !== failedPhoto ? (
        <img
          src={photo}
          alt=""
          className="h-full w-full object-cover object-top"
          /* The photos are waist up, so small ones are zoomed in on the face. */
          style={size < 40 ? { transform: 'scale(1.8)', transformOrigin: '50% 4%' } : undefined}
          onError={() => setFailedPhoto(photo)}
        />
      ) : (
        <User className="h-2/3 w-2/3 text-gray-500" />
      )}
    </span>
  )
}
