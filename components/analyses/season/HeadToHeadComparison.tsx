'use client'

import React, { useEffect, useMemo, useState } from 'react'
import { SeasonData } from '../../../lib/seasonTypes'
import { calculateHeadToHead } from '../../../lib/seasonAggregator'
import CustomSelect from '../../CustomSelect'
import { getDriverColor, getTeamById } from '../../../lib/teamData'
import DriverAvatar from '../../formatting/DriverAvatar'

type HeadToHeadComparisonProps = {
  seasonData: SeasonData
  selectedDrivers?: string[]
}

function formatQualifyingGap(seconds: number | null, driver1: string, driver2: string): string {
  if (seconds == null || Number.isNaN(seconds)) return 'N/A'
  if (seconds === 0) return 'Even'
  const abs = Math.abs(seconds)
  const formatted = abs < 1 ? `${(abs * 1000).toFixed(0)}ms` : `${abs.toFixed(3)}s`
  return `${seconds < 0 ? driver1 : driver2} by ${formatted}`
}

/** The data stores 999 when a driver set no qualifying position. */
const NO_POSITION = 999

function formatPosition(position: number | null | undefined): string {
  return position == null || position >= NO_POSITION ? 'N/A' : `P${position}`
}

export default function HeadToHeadComparison({
  seasonData,
  selectedDrivers = [],
}: HeadToHeadComparisonProps) {
  const driverCodes = useMemo(
    () =>
      Object.values(seasonData.drivers)
        .sort((a, b) => b.totalPoints - a.totalPoints)
        .map((d) => d.driverCode),
    [seasonData.drivers],
  )

  const defaults = useMemo(() => {
    const fromToolbar = selectedDrivers
      .map((c) => c.toUpperCase())
      .filter((c) => driverCodes.includes(c))
    return {
      d1: fromToolbar[0] ?? driverCodes[0] ?? '',
      d2: fromToolbar[1] ?? driverCodes[1] ?? '',
    }
  }, [driverCodes, selectedDrivers])

  const [driver1, setDriver1] = useState(defaults.d1)
  const [driver2, setDriver2] = useState(defaults.d2)

  useEffect(() => {
    setDriver1(defaults.d1)
    setDriver2(defaults.d2)
  }, [defaults.d1, defaults.d2, seasonData.year])

  const h2hData = useMemo(() => {
    if (!driver1 || !driver2 || driver1 === driver2) return null
    return calculateHeadToHead(driver1, driver2, seasonData.rounds)
  }, [driver1, driver2, seasonData.rounds])

  const color1 = getDriverColor(driver1, seasonData.year) ?? '#e10600'
  const color2 = getDriverColor(driver2, seasonData.year) ?? '#ff7c7c'

  const selectOptions = driverCodes.map((code) => {
    const teamId = seasonData.drivers[code]?.teamId
    const team = teamId ? getTeamById(teamId, seasonData.year) : null
    return {
      value: code,
      media: <DriverAvatar code={code} year={seasonData.year} size={24} />,
      label: team ? `${code} · ${team.shortName}` : code,
    }
  })

  return (
    <div className="space-y-4">
      <div className="grid md:grid-cols-2 gap-4">
        <div>
          <label className="text-xs text-gray-400 mb-2 block">Driver 1</label>
          <CustomSelect
            value={driver1}
            onChange={(v) => setDriver1(String(v))}
            options={selectOptions}
          />
        </div>
        <div>
          <label className="text-xs text-gray-400 mb-2 block">Driver 2</label>
          <CustomSelect
            value={driver2}
            onChange={(v) => setDriver2(String(v))}
            options={selectOptions}
          />
        </div>
      </div>

      {h2hData && driver1 !== driver2 ? (
        <>
          <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="border border-gray-700 rounded-lg p-4 bg-gray-800/30">
              <div className="text-xs text-gray-400 mb-2">Qualified ahead</div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-2xl font-bold" style={{ color: color1 }}>
                  {h2hData.qualifyingWins.driver1}
                </span>
                <span className="text-gray-600">–</span>
                <span className="text-2xl font-bold" style={{ color: color2 }}>
                  {h2hData.qualifyingWins.driver2}
                </span>
              </div>
            </div>

            <div className="border border-gray-700 rounded-lg p-4 bg-gray-800/30">
              <div className="text-xs text-gray-400 mb-2">Finished ahead</div>
              <div className="flex items-center justify-between gap-2">
                <span className="text-2xl font-bold" style={{ color: color1 }}>
                  {h2hData.raceWins.driver1}
                </span>
                <span className="text-gray-600">–</span>
                <span className="text-2xl font-bold" style={{ color: color2 }}>
                  {h2hData.raceWins.driver2}
                </span>
              </div>
            </div>

            <div className="border border-gray-700 rounded-lg p-4 bg-gray-800/30">
              <div className="text-xs text-gray-400 mb-2">Points</div>
              <div className="text-2xl font-bold text-gray-100">
                {h2hData.pointsDifference > 0 ? '+' : ''}
                {h2hData.pointsDifference}
              </div>
              <div className="text-[11px] text-gray-500 mt-1">
                {h2hData.pointsScored.driver1} vs {h2hData.pointsScored.driver2}
              </div>
            </div>

            <div className="border border-gray-700 rounded-lg p-4 bg-gray-800/30">
              <div className="text-xs text-gray-400 mb-2">Average qualifying gap</div>
              <div className="text-lg font-semibold text-gray-100">
                {formatQualifyingGap(h2hData.avgQualifyingGap, driver1, driver2)}
              </div>
            </div>
          </div>

          <div className="grid sm:grid-cols-2 gap-3">
            <div className="border border-gray-700 rounded-lg p-3 bg-gray-800/20 text-sm">
              <div className="mb-1 flex items-center gap-1.5 text-xs text-gray-400">
                <DriverAvatar code={driver1} year={seasonData.year} size={20} />
                {driver1} best / worst finish
              </div>
              <div className="text-gray-200">
                {formatPosition(h2hData.driver1BestFinish)} · {formatPosition(h2hData.driver1WorsFinish)}
              </div>
            </div>
            <div className="border border-gray-700 rounded-lg p-3 bg-gray-800/20 text-sm">
              <div className="mb-1 flex items-center gap-1.5 text-xs text-gray-400">
                <DriverAvatar code={driver2} year={seasonData.year} size={20} />
                {driver2} best / worst finish
              </div>
              <div className="text-gray-200">
                {formatPosition(h2hData.driver2BestFinish)} · {formatPosition(h2hData.driver2WorstFinish)}
              </div>
            </div>
          </div>

          <div className="border border-gray-700 rounded-lg overflow-hidden bg-gray-800/30">
            <div className="px-3 py-2.5 border-b border-gray-700 bg-gray-900/40">
              <h3 className="block-title">Round by round</h3>
            </div>
            <div className="overflow-x-auto max-h-[28rem] overflow-y-auto">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-gray-900/95">
                  <tr className="border-b border-gray-700">
                    <th className="text-left py-2.5 px-3 text-gray-400 font-semibold text-xs">Rnd</th>
                    <th className="text-left py-2.5 px-3 text-gray-400 font-semibold text-xs">Track</th>
                    <th className="text-right py-2.5 px-3 text-gray-400 font-semibold text-xs">
                      <span className="inline-flex items-center gap-1.5">
                        <DriverAvatar code={driver1} year={seasonData.year} size={20} />
                        {driver1} Q
                      </span>
                    </th>
                    <th className="text-right py-2.5 px-3 text-gray-400 font-semibold text-xs">
                      <span className="inline-flex items-center gap-1.5">
                        <DriverAvatar code={driver2} year={seasonData.year} size={20} />
                        {driver2} Q
                      </span>
                    </th>
                    <th className="text-right py-2.5 px-3 text-gray-400 font-semibold text-xs">
                      <span className="inline-flex items-center gap-1.5">
                        <DriverAvatar code={driver1} year={seasonData.year} size={20} />
                        {driver1} R
                      </span>
                    </th>
                    <th className="text-right py-2.5 px-3 text-gray-400 font-semibold text-xs">
                      <span className="inline-flex items-center gap-1.5">
                        <DriverAvatar code={driver2} year={seasonData.year} size={20} />
                        {driver2} R
                      </span>
                    </th>
                    <th className="text-right py-2.5 px-3 text-gray-400 font-semibold text-xs">Pts</th>
                  </tr>
                </thead>
                <tbody>
                  {h2hData.raceByRace.map((row) => {
                    const qWinner =
                      row.driver1Quali != null &&
                      row.driver2Quali != null &&
                      row.driver1Quali !== row.driver2Quali
                        ? row.driver1Quali < row.driver2Quali
                          ? 1
                          : 2
                        : 0
                    const rWinner =
                      row.driver1Race != null &&
                      row.driver2Race != null &&
                      row.driver1Race !== row.driver2Race
                        ? row.driver1Race < row.driver2Race
                          ? 1
                          : 2
                        : 0

                    return (
                      <tr key={row.round} className="border-b border-gray-800 hover:bg-gray-800/40">
                        <td className="py-2 px-3 text-gray-400">{row.round}</td>
                        <td className="py-2 px-3 text-gray-200">{row.trackName}</td>
                        <td
                          className={`text-right py-2 px-3 ${
                            qWinner === 1 ? 'text-accent font-semibold' : 'text-gray-300'
                          }`}
                        >
                          {formatPosition(row.driver1Quali)}
                        </td>
                        <td
                          className={`text-right py-2 px-3 ${
                            qWinner === 2 ? 'text-accent font-semibold' : 'text-gray-300'
                          }`}
                        >
                          {formatPosition(row.driver2Quali)}
                        </td>
                        <td
                          className={`text-right py-2 px-3 ${
                            rWinner === 1 ? 'text-accent font-semibold' : 'text-gray-300'
                          }`}
                        >
                          {row.driver1Race != null ? `P${row.driver1Race}` : 'N/A'}
                        </td>
                        <td
                          className={`text-right py-2 px-3 ${
                            rWinner === 2 ? 'text-accent font-semibold' : 'text-gray-300'
                          }`}
                        >
                          {row.driver2Race != null ? `P${row.driver2Race}` : 'N/A'}
                        </td>
                        <td className="text-right py-2 px-3 text-gray-400">
                          {row.driver1Points}–{row.driver2Points}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </>
      ) : (
        <div className="text-center text-gray-400 py-10 border border-dashed border-gray-700 rounded-lg">
          <p>Select two different drivers to compare</p>
        </div>
      )}
    </div>
  )
}
