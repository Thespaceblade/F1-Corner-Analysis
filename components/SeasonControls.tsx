'use client'

import React, { useMemo } from 'react'
import { getSeasonTeams, getDriverColor } from '../lib/teamData'
import DriverAvatar from './formatting/DriverAvatar'

type SeasonControlsProps = {
  year: number
  selectedDrivers: string[]
  onDriversChange: (drivers: string[]) => void
}

/** Driver filter for season views that can show any number of drivers at once. */
export default function SeasonControls({
  year,
  selectedDrivers,
  onDriversChange,
}: SeasonControlsProps) {
  const allCodes = useMemo(
    // A driver who switched teams mid-season is listed under both.
    () =>
      Array.from(
        new Set(getSeasonTeams(year).flatMap((t) => t.drivers.map((d) => d.code.toUpperCase()))),
      ),
    [year],
  )

  const selectedSet = useMemo(
    () => new Set(selectedDrivers.map((c) => c.toUpperCase())),
    [selectedDrivers],
  )

  const toggleDriver = (code: string) => {
    if (selectedSet.has(code)) {
      onDriversChange(selectedDrivers.filter((c) => c.toUpperCase() !== code))
    } else {
      onDriversChange([...selectedDrivers.map((c) => c.toUpperCase()), code])
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <button
        type="button"
        aria-pressed={selectedSet.size === 0}
        onClick={() => onDriversChange([])}
        className={`rounded-md border px-2 py-1 text-[11px] font-medium transition ${
          selectedSet.size === 0
            ? 'border-accent/40 bg-accent/15 text-accent'
            : 'border-gray-700 text-gray-400 hover:border-accent/40 hover:text-accent'
        }`}
      >
        Top 8
      </button>
      {allCodes.map((code) => {
        const active = selectedSet.has(code)
        const color = getDriverColor(code, year) ?? '#e10600'
        return (
          <button
            key={code}
            type="button"
            aria-pressed={active}
            onClick={() => toggleDriver(code)}
            className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-[11px] font-semibold transition ${
              active
                ? 'text-gray-100'
                : 'border-gray-800 text-gray-500 hover:border-gray-600 hover:text-gray-300'
            }`}
            style={
              active ? { backgroundColor: `${color}22`, borderColor: `${color}88` } : undefined
            }
          >
            <DriverAvatar code={code} year={year} size={20} />
            {code}
          </button>
        )
      })}
    </div>
  )
}
