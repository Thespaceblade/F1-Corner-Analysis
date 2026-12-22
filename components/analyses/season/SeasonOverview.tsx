'use client'

import React, { useMemo } from 'react'
import Link from 'next/link'
import { Medal, Target, Trophy, Zap } from 'lucide-react'
import type { DriverSeasonStats, SeasonData } from '../../../lib/seasonTypes'
import { getDriverColor, getDriverName, getTeamById } from '../../../lib/teamData'
import StatisticsCard from './StatisticsCard'
import ChampionshipProgressionChart from './ChampionshipProgressionChart'
import SectionHeader from '../../SectionHeader'
import DriverAvatar from '../../formatting/DriverAvatar'

type SeasonOverviewProps = {
  seasonData: SeasonData
  onOpenDrivers: () => void
  onOpenTeams: () => void
}

const DRIVERS_SHOWN = 10
const FALLBACK_COLOR = '#e10600'

const thClass = 'py-2 px-3 text-gray-500 font-semibold text-[10px] uppercase'
const panelClass = 'border border-gray-700 rounded-lg overflow-hidden backdrop-blur-sm bg-gray-800/30'

function positionColor(position: number): string {
  if (position === 1) return 'text-amber-400'
  if (position === 2) return 'text-gray-300'
  if (position === 3) return 'text-orange-400'
  return 'text-gray-500'
}

const driverName = (code: string) => getDriverName(code) ?? code

function LeaderCard({
  label,
  name,
  color,
  points,
  lead,
  image,
  stats,
}: {
  label: string
  name: string
  color: string
  points: number
  lead: number | null
  image: React.ReactNode
  stats: Array<{ label: string; value: number }>
}) {
  return (
    <div
      className="border rounded-lg p-4 sm:p-5 backdrop-blur-sm"
      style={{
        borderColor: `${color}40`,
        background: `linear-gradient(to bottom right, ${color}10, transparent)`,
      }}
    >
      <div className="flex items-center gap-4">
        {image}
        <div className="min-w-0 flex-1">
          <div className="text-xs text-gray-400">{label}</div>
          <div className="text-lg sm:text-xl font-bold leading-tight text-gray-100">{name}</div>
        </div>
        <div className="shrink-0 text-right">
          <div className="text-2xl sm:text-3xl font-bold tabular-nums text-gray-100">{points}</div>
          <div className="text-xs text-gray-400">points</div>
        </div>
      </div>
      <dl className="mt-4 grid grid-cols-4 gap-3 border-t border-gray-700/60 pt-3">
        {stats.map((stat) => (
          <div key={stat.label}>
            <dt className="text-xs text-gray-400">{stat.label}</dt>
            <dd className="font-semibold tabular-nums text-gray-200">{stat.value}</dd>
          </div>
        ))}
        {lead != null && (
          <div>
            <dt className="text-xs text-gray-400">Lead</dt>
            <dd className="font-semibold tabular-nums text-gray-200">+{lead}</dd>
          </div>
        )}
      </dl>
    </div>
  )
}

/** Everyone tied on the highest value, so a shared record is not credited to one driver. */
function recordHolders(
  drivers: DriverSeasonStats[],
  pick: (driver: DriverSeasonStats) => number,
): { value: number; codes: string[] } | null {
  const value = Math.max(0, ...drivers.map(pick))
  if (value === 0) return null
  return { value, codes: drivers.filter((d) => pick(d) === value).map((d) => d.driverCode) }
}

export default function SeasonOverview({
  seasonData,
  onOpenDrivers,
  onOpenTeams,
}: SeasonOverviewProps) {
  const { year } = seasonData
  const colorOf = (code: string) => getDriverColor(code, year) ?? FALLBACK_COLOR
  const teamOf = (teamId: string | null) => (teamId ? getTeamById(teamId, year) : null)
  const teamLabel = (teamId: string | null) => teamOf(teamId)?.shortName ?? teamId ?? 'N/A'
  const teamLogo = (teamId: string) => teamOf(teamId)?.logoPath ?? `/team-logos/${teamId}.png`

  const drivers = useMemo(
    () => Object.values(seasonData.drivers).sort((a, b) => b.totalPoints - a.totalPoints),
    [seasonData.drivers],
  )
  const teams = useMemo(
    () => Object.values(seasonData.teams).sort((a, b) => b.totalPoints - a.totalPoints),
    [seasonData.teams],
  )

  const races = useMemo(
    () =>
      seasonData.rounds
        .slice()
        .sort((a, b) => a.round - b.round)
        .map((round) => ({
          round: round.round,
          name: round.trackName.replace(/ Grand Prix$/, ''),
          winner: round.results.find((r) => r.position === 1)?.driverCode ?? null,
          pole: round.qualifyingResults.find((q) => q.position === 1)?.driverCode ?? null,
        })),
    [seasonData.rounds],
  )
  const half = Math.ceil(races.length / 2)
  const raceColumns = [races.slice(0, half), races.slice(half)].filter((column) => column.length > 0)

  const records = [
    { label: 'Most wins', unit: 'win', icon: Trophy, record: recordHolders(drivers, (d) => d.raceWins) },
    { label: 'Most podiums', unit: 'podium', icon: Medal, record: recordHolders(drivers, (d) => d.podiums) },
    { label: 'Most poles', unit: 'pole', icon: Target, record: recordHolders(drivers, (d) => d.polePositions) },
    {
      label: 'Most fastest laps',
      unit: 'fastest lap',
      icon: Zap,
      record: recordHolders(drivers, (d) => d.fastestLaps),
    },
  ]

  const leadDriver = drivers[0]
  const leadTeam = teams[0]
  const complete = seasonData.isSeasonComplete

  const driverCell = (code: string | null) =>
    code ? (
      <span className="flex items-center gap-2">
        <DriverAvatar code={code} year={year} size={28} />
        <span>{driverName(code)}</span>
      </span>
    ) : (
      <span className="text-gray-500">N/A</span>
    )

  const openButton = (label: string, onClick: () => void) => (
    <button
      type="button"
      onClick={onClick}
      className="text-xs font-medium text-gray-400 transition hover:text-accent"
    >
      {label}
    </button>
  )

  return (
    <div className="space-y-12">
      {leadDriver && leadTeam && (
        <section>
          <SectionHeader title={complete ? 'Champions' : 'Championship leaders'} />
          <div className="grid gap-4 lg:grid-cols-2">
            <LeaderCard
              label={complete ? 'World champion' : 'Drivers leader'}
              name={driverName(leadDriver.driverCode)}
              color={colorOf(leadDriver.driverCode)}
              points={leadDriver.totalPoints}
              lead={drivers[1] ? leadDriver.totalPoints - drivers[1].totalPoints : null}
              image={
                <DriverAvatar code={leadDriver.driverCode} year={year} size={64} />
              }
              stats={[
                { label: 'Wins', value: leadDriver.raceWins },
                { label: 'Podiums', value: leadDriver.podiums },
                { label: 'Poles', value: leadDriver.polePositions },
              ]}
            />
            <LeaderCard
              label={complete ? 'Constructors champion' : 'Constructors leader'}
              name={teamLabel(leadTeam.teamId)}
              color={teamOf(leadTeam.teamId)?.color ?? FALLBACK_COLOR}
              points={leadTeam.totalPoints}
              lead={teams[1] ? leadTeam.totalPoints - teams[1].totalPoints : null}
              image={
                <div className="h-14 w-14 sm:h-16 sm:w-16 shrink-0">
                  <img
                    src={teamLogo(leadTeam.teamId)}
                    alt=""
                    className="h-full w-full object-contain"
                  />
                </div>
              }
              stats={[
                { label: 'Wins', value: leadTeam.totalWins },
                { label: 'Podiums', value: leadTeam.totalPodiums },
                { label: '1-2s', value: leadTeam.oneTwo },
              ]}
            />
          </div>
        </section>
      )}

      <div className="grid items-start gap-x-6 gap-y-12 lg:grid-cols-2">
        <section>
          <SectionHeader
            title="Driver standings"
            action={openButton(`All ${drivers.length} drivers`, onOpenDrivers)}
          />
          <div className={panelClass}>
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-700 bg-gray-900/50">
                  <th className={`${thClass} text-left`}>Pos</th>
                  <th className={`${thClass} text-left`}>Driver</th>
                  <th className={`${thClass} hidden text-left sm:table-cell`}>Team</th>
                  <th className={`${thClass} text-right`}>Wins</th>
                  <th className={`${thClass} text-right`}>Points</th>
                </tr>
              </thead>
              <tbody>
                {drivers.slice(0, DRIVERS_SHOWN).map((driver, index) => (
                  <tr
                    key={driver.driverCode}
                    className="h-10 border-b border-gray-800/80 transition-colors last:border-b-0 hover:bg-gray-800/40"
                  >
                    <td className={`px-3 font-bold tabular-nums ${positionColor(index + 1)}`}>
                      {index + 1}
                    </td>
                    <td className="px-3 font-medium text-gray-200">
                      <Link
                        href={`/drivers/${encodeURIComponent(driver.driverCode)}?year=${year}`}
                        className="hover:text-accent"
                      >
                        {driverCell(driver.driverCode)}
                      </Link>
                    </td>
                    <td className="hidden px-3 text-gray-400 sm:table-cell">
                      {teamLabel(driver.teamId)}
                    </td>
                    <td className="px-3 text-right tabular-nums text-gray-400">{driver.raceWins}</td>
                    <td className="px-3 text-right font-semibold tabular-nums text-gray-100">
                      {driver.totalPoints}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section>
          <SectionHeader title="Constructor standings" action={openButton('Team details', onOpenTeams)} />
          <div className={panelClass}>
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-700 bg-gray-900/50">
                  <th className={`${thClass} text-left`}>Pos</th>
                  <th className={`${thClass} text-left`}>Team</th>
                  <th className={`${thClass} text-right`}>Wins</th>
                  <th className={`${thClass} text-right`}>Points</th>
                </tr>
              </thead>
              <tbody>
                {teams.map((team, index) => (
                  <tr
                    key={team.teamId}
                    className="h-10 border-b border-gray-800/80 transition-colors last:border-b-0 hover:bg-gray-800/40"
                  >
                    <td className={`px-3 font-bold tabular-nums ${positionColor(index + 1)}`}>
                      {index + 1}
                    </td>
                    <td className="px-3 font-medium text-gray-200">
                      <Link
                        href={`/teams/${encodeURIComponent(team.teamId)}?year=${year}`}
                        className="flex items-center gap-2 hover:text-accent"
                      >
                        <img
                          src={teamLogo(team.teamId)}
                          alt=""
                          className="h-6 w-6 shrink-0 object-contain"
                        />
                        {teamLabel(team.teamId)}
                      </Link>
                    </td>
                    <td className="px-3 text-right tabular-nums text-gray-400">{team.totalWins}</td>
                    <td className="px-3 text-right font-semibold tabular-nums text-gray-100">
                      {team.totalPoints}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      {races.length > 0 && <ChampionshipProgressionChart seasonData={seasonData} />}

      {races.length > 0 && (
        <section>
          <SectionHeader title="Race results" />
          <div className="grid items-start lg:grid-cols-2 lg:gap-4">
            {raceColumns.map((column, columnIndex) => (
              <div
                key={column[0].round}
                className={`${panelClass} ${
                  /* On one column the two halves join into a single table. */
                  columnIndex === 0
                    ? raceColumns.length > 1
                      ? 'max-lg:rounded-b-none'
                      : ''
                    : 'max-lg:rounded-t-none max-lg:border-t-0'
                }`}
              >
                <table className="w-full table-fixed text-sm">
                  <colgroup>
                    <col className="w-9 sm:w-12" />
                    <col />
                    <col className="w-[42%] sm:w-[40%]" />
                    <col className="w-12 sm:w-24" />
                  </colgroup>
                  <thead className={columnIndex > 0 ? 'max-lg:sr-only' : undefined}>
                    <tr className="border-b border-gray-700 bg-gray-900/50">
                      <th className={`${thClass} max-sm:px-2 text-left`}>Rnd</th>
                      <th className={`${thClass} max-sm:px-2 text-left`}>Grand Prix</th>
                      <th className={`${thClass} max-sm:px-2 text-left`}>Winner</th>
                      <th className={`${thClass} max-sm:px-2 text-left`}>Pole</th>
                    </tr>
                  </thead>
                  <tbody>
                    {column.map((race) => (
                      <tr
                        key={race.round}
                        className="h-10 border-b border-gray-800/80 transition-colors last:border-b-0 hover:bg-gray-800/40"
                      >
                        <td className="px-2 sm:px-3 tabular-nums text-gray-500">{race.round}</td>
                        <td className="px-2 sm:px-3 text-gray-300">{race.name}</td>
                        <td className="px-2 sm:px-3 font-medium text-gray-200">{driverCell(race.winner)}</td>
                        <td className="px-2 sm:px-3 text-gray-400">
                          {race.pole ? (
                            <span className="flex items-center gap-1.5">
                              <DriverAvatar code={race.pole} year={year} size={24} className="max-sm:hidden" />
                              {race.pole}
                            </span>
                          ) : (
                            'N/A'
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
          </div>
        </section>
      )}

      {records.some(({ record }) => record) && (
        <section>
          <SectionHeader title="Season bests" />
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {records.map(({ label, unit, icon, record }) =>
              record ? (
                <StatisticsCard
                  key={label}
                  label={label}
                  media={
                    <span className="flex -space-x-2">
                      {record.codes.map((code) => (
                        <DriverAvatar key={code} code={code} year={year} size={36} />
                      ))}
                    </span>
                  }
                  value={
                    record.codes.length === 1 ? driverName(record.codes[0]) : record.codes.join(', ')
                  }
                  description={`${record.value} ${unit}${record.value === 1 ? '' : 's'}`}
                  icon={icon}
                  color={colorOf(record.codes[0])}
                  size="sm"
                />
              ) : null,
            )}
          </div>
        </section>
      )}
    </div>
  )
}
