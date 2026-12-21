'use client'

import React from 'react'
import DriverAvatar from './DriverAvatar'

const PHOTO = 20

type DriverLegendProps = {
  year?: number
  /** Filled in by Recharts when passed as `<Legend content={...} />`. */
  payload?: Array<{ value?: string; color?: string }>
}

/** Recharts legend for charts with one series per driver. */
export function DriverLegend({ year, payload = [] }: DriverLegendProps) {
  return (
    <ul className="flex flex-wrap items-center justify-center gap-x-4 gap-y-2 pt-2 text-xs text-gray-200">
      {payload.map(({ value, color }) =>
        value ? (
          <li key={value} className="flex items-center gap-1.5">
            <span className="h-0.5 w-4" style={{ backgroundColor: color }} aria-hidden="true" />
            <DriverAvatar code={value} year={year} size={PHOTO} />
            {value}
          </li>
        ) : null,
      )}
    </ul>
  )
}

type DriverTickProps = {
  /** Which axis the tick belongs to: photo above the code on x, beside it on y. */
  axis: 'x' | 'y'
  year?: number
  fill?: string
  /** Filled in by Recharts when passed as `<XAxis tick={...} />`. */
  x?: number
  y?: number
  payload?: { value: string }
}

/** Recharts axis tick for axes whose categories are driver codes. */
export function DriverTick({ axis, year, fill = '#f0f0f0', x = 0, y = 0, payload }: DriverTickProps) {
  if (!payload) return null
  const photoX = axis === 'x' ? x - PHOTO / 2 : x - PHOTO
  const photoY = axis === 'x' ? y : y - PHOTO / 2

  return (
    <g>
      <foreignObject x={photoX} y={photoY} width={PHOTO} height={PHOTO}>
        <DriverAvatar code={payload.value} year={year} size={PHOTO} className="align-top" />
      </foreignObject>
      <text
        x={axis === 'x' ? x : x - PHOTO - 6}
        y={axis === 'x' ? y + PHOTO + 12 : y}
        textAnchor={axis === 'x' ? 'middle' : 'end'}
        dominantBaseline={axis === 'x' ? undefined : 'central'}
        fill={fill}
        fontSize={11}
      >
        {payload.value}
      </text>
    </g>
  )
}
