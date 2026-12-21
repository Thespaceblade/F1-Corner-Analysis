'use client'

import React, { useMemo, useState } from 'react'
import { SeasonData } from '../../../lib/seasonTypes'
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from 'recharts'
import { getDriverColor, getTeamById } from '../../../lib/teamData'
import SectionHeader from '../../SectionHeader'
import DriverAvatar from '../../formatting/DriverAvatar'

type ChampionshipProgressionChartProps = {
  seasonData: SeasonData
}

const DEFAULT_LINES = 5
const MAX_LINES = 8
const CHIPS_SHOWN = 10

export default function ChampionshipProgressionChart({
  seasonData,
}: ChampionshipProgressionChartProps) {
  const [championshipType, setChampionshipType] = useState<'drivers' | 'constructors'>('drivers')
  /** Null until the user picks lines, so the default follows the standings. */
  const [pickedEntities, setPickedEntities] = useState<string[] | null>(null)
  const [showAll, setShowAll] = useState(false)

  const progression = seasonData.championshipProgression

  const allEntities = useMemo(() => {
    if (championshipType === 'drivers') {
      return Object.values(seasonData.drivers)
        .sort((a, b) => b.totalPoints - a.totalPoints)
        .map((d) => d.driverCode)
    }
    return Object.values(seasonData.teams)
      .sort((a, b) => b.totalPoints - a.totalPoints)
      .map((t) => t.teamId)
  }, [championshipType, seasonData])

  const selectedEntities = useMemo(
    () =>
      pickedEntities?.filter((entity) => allEntities.includes(entity)) ??
      allEntities.slice(0, DEFAULT_LINES),
    [allEntities, pickedEntities],
  )

  const visibleEntities = showAll
    ? allEntities
    : allEntities.filter((entity, index) => index < CHIPS_SHOWN || selectedEntities.includes(entity))
  const hiddenCount = allEntities.length - visibleEntities.length

  const chartData = useMemo(() => {
    const maxRound = Math.max(0, ...seasonData.rounds.map((r) => r.round))
    const data: Array<Record<string, number | null>> = []

    for (let round = 1; round <= maxRound; round++) {
      const dataPoint: Record<string, number | null> = { round }
      for (const entity of selectedEntities) {
        const series =
          championshipType === 'drivers'
            ? progression.drivers[entity]
            : progression.constructors[entity]
        const roundData = series?.find((p) => p.round === round)
        dataPoint[entity] = roundData?.points ?? null
      }
      data.push(dataPoint)
    }

    return data
  }, [championshipType, selectedEntities, progression, seasonData.rounds])

  const switchType = (type: 'drivers' | 'constructors') => {
    setChampionshipType(type)
    setPickedEntities(null)
    setShowAll(false)
  }

  const toggleEntity = (entity: string) => {
    if (selectedEntities.includes(entity)) {
      if (selectedEntities.length > 1) {
        setPickedEntities(selectedEntities.filter((e) => e !== entity))
      }
    } else if (selectedEntities.length < MAX_LINES) {
      setPickedEntities([...selectedEntities, entity])
    }
  }

  const entityColor = (entity: string) =>
    (championshipType === 'drivers'
      ? getDriverColor(entity, seasonData.year)
      : getTeamById(entity, seasonData.year)?.color) ?? '#e10600'

  /** Teammates share a team color, so the lower scoring one is drawn dashed. */
  const isDashed = (entity: string) =>
    championshipType === 'drivers' &&
    allEntities
      .slice(0, allEntities.indexOf(entity))
      .some((other) => selectedEntities.includes(other) && entityColor(other) === entityColor(entity))

  const entityLabel = (entity: string) => {
    if (championshipType === 'drivers') return entity
    return getTeamById(entity, seasonData.year)?.shortName ?? entity
  }

  return (
    <section className="space-y-3">
      <SectionHeader
        title="Points by round"
        action={
          <div className="flex gap-2">
            {(['drivers', 'constructors'] as const).map((type) => (
              <button
                key={type}
                type="button"
                aria-pressed={championshipType === type}
                onClick={() => switchType(type)}
                className={`px-3 py-1.5 text-xs rounded border transition ${
                  championshipType === type
                    ? 'bg-accent/15 text-accent border-accent/40'
                    : 'bg-gray-800 text-gray-400 border-gray-700 hover:border-accent/40'
                }`}
              >
                {type === 'drivers' ? 'Drivers' : 'Constructors'}
              </button>
            ))}
          </div>
        }
      />

      <div className="flex flex-wrap items-center gap-1.5">
        {visibleEntities.map((entity) => {
          const active = selectedEntities.includes(entity)
          const color = entityColor(entity)
          return (
            <button
              key={entity}
              type="button"
              aria-pressed={active}
              onClick={() => toggleEntity(entity)}
              disabled={!active && selectedEntities.length >= MAX_LINES}
              className={`inline-flex items-center gap-1.5 px-2 py-1 text-[11px] rounded border transition disabled:cursor-not-allowed disabled:opacity-40 ${
                active
                  ? 'text-gray-100'
                  : 'border-gray-800 text-gray-500 hover:border-gray-600'
              }`}
              style={active ? { backgroundColor: `${color}22`, borderColor: `${color}88` } : undefined}
            >
              {active && (
                <span
                  className="w-4 border-t-2"
                  style={{ borderColor: color, borderTopStyle: isDashed(entity) ? 'dashed' : 'solid' }}
                  aria-hidden="true"
                />
              )}
              {championshipType === 'drivers' && (
                <DriverAvatar code={entity} year={seasonData.year} size={20} />
              )}
              {entityLabel(entity)}
            </button>
          )
        })}
        {(hiddenCount > 0 || showAll) && (
          <button
            type="button"
            onClick={() => setShowAll((prev) => !prev)}
            className="px-2 py-1 text-[11px] font-medium text-gray-400 transition hover:text-accent"
          >
            {showAll ? 'Show fewer' : `${hiddenCount} more`}
          </button>
        )}
      </div>

      <div className="border border-gray-700 rounded-lg p-4 backdrop-blur-sm bg-gray-800/30">
        <div className="h-72 sm:h-96">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={chartData} margin={{ top: 10, right: 20, left: 0, bottom: 20 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#3f3f46" opacity={0.3} />
              <XAxis
                dataKey="round"
                stroke="#a1a1aa"
                tick={{ fill: '#f0f0f0', fontSize: 11 }}
                tickLine={{ stroke: '#3f3f46' }}
                axisLine={{ stroke: '#3f3f46' }}
                label={{
                  value: 'Round',
                  position: 'insideBottom',
                  offset: -10,
                  fill: '#a1a1aa',
                  fontSize: 12,
                }}
              />
              <YAxis
                stroke="#a1a1aa"
                tick={{ fill: '#f0f0f0', fontSize: 11 }}
                tickLine={{ stroke: '#3f3f46' }}
                axisLine={{ stroke: '#3f3f46' }}
              />
              <Tooltip
                labelFormatter={(round) => `Round ${round}`}
                itemSorter={(item) => -Number(item.value ?? 0)}
                contentStyle={{
                  backgroundColor: '#18181b',
                  border: '1px solid #3f3f46',
                  borderRadius: '0.5rem',
                  fontSize: '12px',
                  color: '#f0f0f0',
                }}
              />
              {selectedEntities.map((entity) => (
                <Line
                  key={entity}
                  type="monotone"
                  dataKey={entity}
                  name={entityLabel(entity)}
                  stroke={entityColor(entity)}
                  strokeDasharray={isDashed(entity) ? '6 4' : undefined}
                  strokeWidth={2.5}
                  dot={false}
                  activeDot={{ r: 5, strokeWidth: 2 }}
                  connectNulls
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>
    </section>
  )
}
