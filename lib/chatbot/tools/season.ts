/**
 * Season level tools: how cars, drivers and races compare over a year.
 * Everything comes from the committed season caches, so these are fast.
 */

import { getCalendarForYear, getAvailableCalendarYears } from '../../calendarData'
import { normalizeRaceStatus } from '../../raceStatus'
import { trackInfo } from '../../trackInfo'
import type { QualifyingResultEntry, RaceResultEntry, RoundResult, SeasonData } from '../../seasonTypes'
import { teamCornering, teamTyreWear } from './analytics'
import {
  driverLabel,
  findRound,
  lapTime,
  loadSeason,
  mean,
  median,
  resolveDrivers,
  resolveRound,
  resolveYear,
  round,
  signed,
  table,
  teamLabel,
  ToolInputError,
  trackKey,
  type ToolArgs,
} from './shared'

function pickRounds(season: SeasonData, args: ToolArgs): { rounds: RoundResult[]; span: string } {
  const from = args.from_round ? Number(args.from_round) : 1
  const to = args.to_round ? Number(args.to_round) : Number.POSITIVE_INFINITY
  const rounds = season.rounds.filter((entry) => entry.round >= from && entry.round <= to)
  if (!rounds.length) throw new ToolInputError(`No completed ${season.year} rounds in that range.`)
  const last = rounds[rounds.length - 1].round
  const whole = rounds.length === season.rounds.length
  return {
    rounds,
    span: whole
      ? `${season.year}, ${rounds.length} of ${season.totalRaces} races${season.isSeasonComplete ? ' (season complete)' : ''}`
      : `${season.year}, rounds ${rounds[0].round} to ${last}`,
  }
}

const status = (result: RaceResultEntry) => normalizeRaceStatus(result.status)
const started = (result: RaceResultEntry) => status(result) !== 'DNS'
const finished = (result: RaceResultEntry) => status(result) === 'Finished'

function bestQualifyingTime(entry: QualifyingResultEntry): number | null {
  const times = [entry.time, entry.q1Time, entry.q2Time, entry.q3Time].filter(
    (time): time is number => typeof time === 'number' && time > 0,
  )
  return times.length ? Math.min(...times) : null
}

/** Gap in the last segment both drivers set a time in, so track evolution cancels out. */
export function qualifyingGap(a: QualifyingResultEntry, b: QualifyingResultEntry): number | null {
  for (const key of ['q3Time', 'q2Time', 'q1Time'] as const) {
    const [ta, tb] = [a[key], b[key]]
    if (ta && tb) return ta - tb
  }
  return null
}

function sum(values: number[]): number {
  return values.reduce((a, b) => a + b, 0)
}

export async function compareCars(args: ToolArgs): Promise<string> {
  const year = resolveYear(args.year)
  const season = await loadSeason(year)
  const { rounds, span } = pickRounds(season, args)
  const teamIds = new Set(rounds.flatMap((entry) => entry.results.map((result) => result.teamId)))
  const [cornering, tyres] = await Promise.all([teamCornering(year), teamTyreWear(year)])

  const rows = Array.from(teamIds)
    .filter((teamId): teamId is string => Boolean(teamId))
    .map((teamId) => {
      const results = rounds.flatMap((entry) => entry.results.filter((result) => result.teamId === teamId))
      const gaps: number[] = []
      let poles = 0
      let oneTwos = 0
      for (const entry of rounds) {
        const all = entry.qualifyingResults.map(bestQualifyingTime).filter((time): time is number => time !== null)
        const own = entry.qualifyingResults
          .filter((result) => result.teamId === teamId)
          .map(bestQualifyingTime)
          .filter((time): time is number => time !== null)
        if (all.length && own.length) gaps.push((Math.min(...own) / Math.min(...all) - 1) * 100)
        if (entry.qualifyingResults.some((result) => result.teamId === teamId && result.position === 1)) poles += 1
        if (entry.results.filter((result) => result.teamId === teamId && result.position <= 2).length === 2) oneTwos += 1
      }
      const corner = cornering.get(teamId)
      return {
        points: sum(results.map((result) => result.points)),
        cells: [
          teamLabel(teamId, year),
          sum(results.map((result) => result.points)),
          results.filter((result) => result.position === 1).length,
          poles,
          results.filter((result) => result.position <= 3).length,
          oneTwos,
          results.filter((result) => status(result) === 'DNF').length,
          round(median(gaps), 2),
          signed(corner?.slow, 1),
          signed(corner?.medium, 1),
          signed(corner?.fast, 1),
          signed(tyres.get(teamId), 3),
        ],
      }
    })
    .sort((a, b) => b.points - a.points)

  return [
    `Cars, ${span}. Points include sprints; wins, podiums and DNFs are Grands Prix only. DNFs include crashes.`,
    'quali_gap_% = median gap of the team\'s quicker car to the fastest qualifying time (0 = usually fastest). It is the cleanest measure of raw pace.',
    `slow/med/fast = minimum corner speed vs field in km/h (whole ${year} season, higher is better). tyre = degradation vs rivals in s per lap (whole season, lower is better).`,
    table(
      ['team', 'points', 'wins', 'poles', 'podiums', '1-2s', 'DNFs', 'quali_gap_%', 'slow', 'med', 'fast', 'tyre'],
      rows.map((row) => row.cells),
    ),
  ].join('\n')
}

export async function compareDriversSeason(args: ToolArgs): Promise<string> {
  const year = resolveYear(args.year)
  const season = await loadSeason(year)
  const { rounds, span } = pickRounds(season, args)
  const wanted = resolveDrivers(args.drivers)
  const codes = new Set(rounds.flatMap((entry) => entry.results.map((result) => result.driverCode)))
  const missing = wanted.filter((code) => !codes.has(code))

  const rows = Array.from(codes)
    .filter((code) => !wanted.length || wanted.includes(code))
    .map((code) => {
      const results: RaceResultEntry[] = []
      const qualifying: number[] = []
      const gaps: number[] = []
      let poles = 0
      let teamPoints = 0
      let teamId: string | null = null
      const quali = { won: 0, total: 0 }
      const race = { won: 0, total: 0 }

      for (const entry of rounds) {
        const own = entry.results.find((result) => result.driverCode === code)
        const ownQuali = entry.qualifyingResults.find((result) => result.driverCode === code)
        const team = own?.teamId ?? ownQuali?.teamId ?? null
        if (own) {
          results.push(own)
          teamPoints += sum(entry.results.filter((result) => result.teamId === team).map((result) => result.points))
        }
        if (team) teamId = team
        if (ownQuali && ownQuali.position > 0 && ownQuali.position < 100) {
          qualifying.push(ownQuali.position)
          if (ownQuali.position === 1) poles += 1
        }
        const mate = entry.results.find((result) => result.driverCode !== code && team && result.teamId === team)
        const mateQuali = entry.qualifyingResults.find(
          (result) => result.driverCode !== code && team && result.teamId === team,
        )
        if (ownQuali && mateQuali) {
          quali.total += 1
          if (ownQuali.position < mateQuali.position) quali.won += 1
          const gap = qualifyingGap(ownQuali, mateQuali)
          if (gap !== null) gaps.push(gap)
        }
        if (own && mate && finished(own) && finished(mate)) {
          race.total += 1
          if (own.position < mate.position) race.won += 1
        }
      }

      const points = sum(results.map((result) => result.points))
      return {
        points,
        cells: [
          driverLabel(code),
          teamLabel(teamId, year),
          points,
          results.filter((result) => result.position === 1).length,
          poles,
          results.filter((result) => result.position <= 3).length,
          results.filter(started).length,
          results.filter((result) => status(result) === 'DNF').length,
          round(mean(results.filter(finished).map((result) => result.position)), 1),
          round(mean(qualifying), 1),
          `${quali.won}-${quali.total - quali.won}`,
          signed(median(gaps), 3),
          `${race.won}-${race.total - race.won}`,
          teamPoints ? Math.round((points / teamPoints) * 100) : null,
        ],
      }
    })
    .sort((a, b) => b.points - a.points)

  if (!rows.length) throw new ToolInputError(`${wanted.map(driverLabel).join(', ')} did not race in ${span}.`)
  const shown = rows.slice(0, 24)
  return [
    `Drivers, ${span}, in championship points order. Points include sprints; wins, podiums and DNFs are Grands Prix only.`,
    'vs_mate columns compare with the teammate in the same car, the fairest measure of the driver: quali and race are won-lost, gap is median seconds (negative = faster than teammate). share_% = share of the team\'s points. avg_finish counts finishes only.',
    missing.length ? `Did not race in this span: ${missing.map(driverLabel).join(', ')}.` : '',
    table(
      ['driver', 'team', 'points', 'wins', 'poles', 'podiums', 'starts', 'DNFs', 'avg_finish', 'avg_quali', 'quali_vs_mate', 'gap_vs_mate', 'race_vs_mate', 'share_%'],
      shown.map((row) => row.cells),
    ),
  ]
    .filter(Boolean)
    .join('\n')
}

export async function seasonSummary(args: ToolArgs): Promise<string> {
  const year = resolveYear(args.year)
  const season = await loadSeason(year)
  const calendar = getCalendarForYear(year)
  const rows = season.rounds.map((entry) => {
    const winner = entry.results.find((result) => result.position === 1)
    const pole = entry.qualifyingResults.find((result) => result.position === 1)
    const fastest = entry.results.find((result) => result.fastestLap)
    const [first, second] = entry.driverStandings
    const info = calendar?.rounds.find((item) => item.id === entry.trackId)
    return [
      entry.round,
      entry.trackName.replace(' Grand Prix', ''),
      info?.location,
      info?.sprint ? 'yes' : '',
      winner && `${winner.driverCode} ${teamLabel(winner.teamId, year)}`,
      pole?.driverCode,
      fastest?.driverCode,
      first && `${first.driverCode} ${first.points}`,
      first && second && `${second.driverCode} +${first.points - second.points}`,
    ]
  })
  const { driver, constructor: team } = season.champion
  const upcoming = (calendar?.rounds ?? []).filter((entry) => entry.status === 'upcoming').map((entry) => entry.name)
  return [
    `${year} season, ${season.completedRaces} of ${season.totalRaces} races done.`,
    driver && team
      ? `Champions: ${driverLabel(driver)} and ${teamLabel(team, year)}.`
      : 'No champion yet: the season is not finished.',
    upcoming.length ? `Still to come: ${upcoming.join(', ')}.` : '',
    table(['round', 'race', 'location', 'sprint', 'winner', 'pole', 'fastest_lap', 'points_leader', 'second_and_gap'], rows),
  ]
    .filter(Boolean)
    .join('\n')
}

export function raceTable(results: RaceResultEntry[], year: number): string {
  return table(
    ['pos', 'driver', 'team', 'grid', 'points', 'laps', 'status'],
    [...results]
      .sort((a, b) => a.position - b.position)
      .map((result) => [
        result.position,
        driverLabel(result.driverCode),
        teamLabel(result.teamId, year),
        result.gridPosition === 0 ? 'pit lane' : result.gridPosition,
        result.points,
        result.lapsCompleted,
        `${result.status}${result.fastestLap ? ', fastest lap' : ''}`,
      ]),
  )
}

export async function raceWeekend(args: ToolArgs): Promise<string> {
  const year = resolveYear(args.year)
  const season = await loadSeason(year)
  const info = resolveRound(year, args.round)
  const entry = season.rounds.find((item) => item.round === info.round)
  if (!entry) throw new ToolInputError(`The ${year} ${info.name} has no results yet.`)
  const qualifying = [...entry.qualifyingResults].sort((a, b) => a.position - b.position)
  return [
    `${year} ${info.name}, round ${info.round}, ${info.location}, ${info.date}.${info.sprint ? ' Sprint weekend: race points below include sprint points.' : ''}`,
    'Race:',
    raceTable(entry.results, year),
    'Qualifying:',
    table(
      ['pos', 'driver', 'q1', 'q2', 'q3'],
      qualifying.map((result) => [
        result.position,
        result.driverCode,
        lapTime(result.q1Time),
        lapTime(result.q2Time),
        lapTime(result.q3Time),
      ]),
    ),
  ].join('\n')
}

export async function driverResults(args: ToolArgs): Promise<string> {
  const year = resolveYear(args.year)
  const season = await loadSeason(year)
  const { rounds, span } = pickRounds(season, args)
  const codes = resolveDrivers(args.drivers).slice(0, 2)
  if (!codes.length) throw new ToolInputError('Give one or two drivers.')

  const describe = (entry: RoundResult, code: string) => {
    const race = entry.results.find((result) => result.driverCode === code)
    const quali = entry.qualifyingResults.find((result) => result.driverCode === code)
    const outcome = race ? (finished(race) ? `P${race.position}` : status(race)) : null
    return [quali ? quali.position : null, race?.gridPosition, outcome, race?.points]
  }
  const headers = ['round', 'race', ...codes.flatMap((code) => ['quali', 'grid', 'race', 'points'].map((key) => `${code}_${key}`))]
  const lines = [
    `Results by round, ${span}: ${codes.map(driverLabel).join(' and ')}. Points include sprints.`,
    table(headers, rounds.map((entry) => [entry.round, entry.trackName.replace(' Grand Prix', ''), ...codes.flatMap((code) => describe(entry, code))])),
  ]
  if (codes.length === 2) {
    const [a, b] = codes
    let quali = 0
    let qualiTotal = 0
    let race = 0
    let raceTotal = 0
    for (const entry of rounds) {
      const find = (code: string) => ({
        race: entry.results.find((result) => result.driverCode === code),
        quali: entry.qualifyingResults.find((result) => result.driverCode === code),
      })
      const [ra, rb] = [find(a), find(b)]
      if (ra.quali && rb.quali) {
        qualiTotal += 1
        if (ra.quali.position < rb.quali.position) quali += 1
      }
      if (ra.race && rb.race && finished(ra.race) && finished(rb.race)) {
        raceTotal += 1
        if (ra.race.position < rb.race.position) race += 1
      }
    }
    lines.push(`Head to head ${a}-${b}: qualifying ${quali}-${qualiTotal - quali}, races both finished ${race}-${raceTotal - race}.`)
  }
  return lines.join('\n')
}

export async function circuitHistory(args: ToolArgs): Promise<string> {
  const lines: string[] = []
  const rows: Array<Array<string | number | null | undefined>> = []
  for (const year of getAvailableCalendarYears()) {
    const info = findRound(year, args.circuit)
    if (!info) continue
    const facts = trackInfo[trackKey(year, info.id)]
    const line = facts && `${facts.location}: length ${facts.trackLength ?? '-'}, first Grand Prix ${facts.firstGrandPrix ?? '-'}. ${(facts.funFacts ?? []).join('. ')}`
    if (line && !lines.includes(line)) lines.push(line)
    const entry = (await loadSeason(year)).rounds.find((item) => item.round === info.round)
    if (!entry) continue
    const podium = [1, 2, 3].map((pos) => entry.results.find((result) => result.position === pos)?.driverCode)
    const pole = entry.qualifyingResults.find((result) => result.position === 1)
    rows.push([year, info.name, info.location, podium.join(' '), pole?.driverCode, lapTime(pole && bestQualifyingTime(pole)), entry.results.filter((result) => status(result) === 'DNF').length])
  }
  if (!rows.length) throw new ToolInputError(`No circuit "${String(args.circuit ?? '')}" on the 2024 onwards calendars.`)
  return [...lines, table(['year', 'race', 'location', 'podium', 'pole', 'pole_time', 'DNFs'], rows)].join('\n')
}

