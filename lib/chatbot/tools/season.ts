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
  rankLines,
  resolveRound,
  resolveTeam,
  resolveYear,
  round,
  signed,
  table,
  teamLabel,
  ToolInputError,
  trackKey,
  versusLines,
  type Metric,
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

/** One row per team with everything a car is judged on, in points order. */
async function carRows(year: number, rounds: RoundResult[]) {
  const teamIds = new Set(rounds.flatMap((entry) => entry.results.map((result) => result.teamId)))
  const [cornering, tyres] = await Promise.all([teamCornering(year), teamTyreWear(year)])

  return Array.from(teamIds)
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
        teamId,
        points: sum(results.map((result) => result.points)),
        wins: results.filter((result) => result.position === 1).length,
        poles,
        podiums: results.filter((result) => result.position <= 3).length,
        oneTwos,
        dnfs: results.filter((result) => status(result) === 'DNF').length,
        gap: median(gaps),
        slow: corner?.slow,
        medium: corner?.medium,
        fast: corner?.fast,
        tyre: tyres.get(teamId),
      }
    })
    .sort((a, b) => b.points - a.points)
}

type Car = Awaited<ReturnType<typeof carRows>>[number]

export async function compareCars(args: ToolArgs): Promise<string> {
  const year = resolveYear(args.year)
  const season = await loadSeason(year)
  const { rounds, span } = pickRounds(season, args)
  const rows = await carRows(year, rounds)

  const kmh = (value: number) => `${signed(value, 1)} km/h`
  const metrics: Metric<Car>[] = [
    { name: 'Points', value: (row) => row.points, better: 'higher' },
    { name: 'Wins', value: (row) => row.wins, better: 'higher' },
    { name: 'Poles', value: (row) => row.poles, better: 'higher' },
    { name: 'Podiums', value: (row) => row.podiums, better: 'higher' },
    { name: 'One-two finishes', value: (row) => row.oneTwos, better: 'higher' },
    { name: 'Fewest DNFs', value: (row) => row.dnfs, better: 'lower' },
    { name: 'Raw qualifying pace', value: (row) => row.gap, better: 'lower', tie: 0.05, format: (value) => `${round(value, 2)}% off` },
    { name: 'Slow corner speed', value: (row) => row.slow, better: 'higher', tie: 0.5, format: kmh },
    { name: 'Medium corner speed', value: (row) => row.medium, better: 'higher', tie: 0.5, format: kmh },
    { name: 'Fast corner speed', value: (row) => row.fast, better: 'higher', tie: 0.5, format: kmh },
    { name: 'Tyre wear', value: (row) => row.tyre, better: 'lower', tie: 0.005, format: (value) => `${signed(value, 3)} s per lap` },
  ]
  const label = (row: Car) => teamLabel(row.teamId, year)
  const wanted = Array.isArray(args.teams) ? Array.from(new Set(args.teams.map((team) => resolveTeam(team, year)))) : []
  const pair = wanted.map((teamId) => rows.find((row) => row.teamId === teamId)).filter((row): row is Car => Boolean(row))
  const before = await seasonBefore(year)
  const earlier = pair.length === 1 ? before.find((row) => sameTeam(pair[0], row)) : undefined
  const mostDnfs = [...rows].sort((a, b) => b.dnfs - a.dnfs).slice(0, 3)
  return [
    `Cars, ${span}. Points include sprints; the other counts are Grands Prix only. DNFs include crashes.`,
    "Raw qualifying pace = the quicker car's typical gap to the fastest time of qualifying (0% = usually fastest). It is the cleanest measure of the car.",
    `Corner speed = minimum speed against the field average. Tyre wear = time lost per lap of tyre age against rivals, negative is better. Both cover the whole ${year} season.`,
    ...(yearOnYear(year, rows, before)),
    `Most DNFs, worst first: ${mostDnfs.map((row) => `${label(row)} ${row.dnfs}`).join(', ')}.`,
    ...(pair.length === 2
      ? versusLines(pair[0], pair[1], label, metrics)
      : pair.length === 1 && earlier
        ? versusLines(pair[0], earlier, (row) => (row === earlier ? `The ${year - 1} ${teamLabel(row.teamId, year - 1)}` : `The ${year} ${label(row)}`), metrics)
        : rankLines(pair.length ? pair : rows, label, metrics.filter((metric) => !['Points', 'Wins', 'Poles'].includes(metric.name)))),
  ].join('\n')
}

// Teams stored under a new id since 2026.
const OLD_TEAM_IDS: Record<string, string> = { audi: 'stake', 'racing-bulls': 'visa-rb' }
const sameTeam = (now: Car, then: Car) => then.teamId === now.teamId || then.teamId === OLD_TEAM_IDS[now.teamId]

async function seasonBefore(year: number): Promise<Car[]> {
  return getAvailableCalendarYears().includes(year - 1) ? carRows(year - 1, (await loadSeason(year - 1)).rounds) : []
}

/** The table, with each team's place and numbers a year earlier alongside, so a rise or fall can be described. */
function yearOnYear(year: number, rows: Car[], before: Car[]): string[] {
  const facts = (row: Car, place: number) =>
    `P${place}, ${row.points} points, wins ${row.wins}, poles ${row.poles}, raw qualifying pace ${round(row.gap, 2)}% off`
  return rows.map((row, index) => {
    const then = before.findIndex((old) => sameTeam(row, old))
    const change = then === -1 ? 0 : row.points - before[then].points
    return `${teamLabel(row.teamId, year)}: ${facts(row, index + 1)}.${
      then === -1 ? '' : ` In ${year - 1}: ${facts(before[then], then + 1)}. ${change >= 0 ? 'Gained' : 'Lost'} ${Math.abs(change)} points.`
    }`
  })
}

/** Where one driver stood in the championship, so a verdict on them is not made in isolation. */
async function fieldLeaders(season: SeasonData, code: string): Promise<string> {
  const standings = season.rounds[season.rounds.length - 1]?.driverStandings ?? []
  const place = standings.findIndex((row) => row.driverCode === code) + 1
  if (!place) return ''
  const top = standings.slice(0, 3).map((row, index) => `${index + 1}. ${driverLabel(row.driverCode)} ${row.points}`)
  return `Championship: ${driverLabel(code)} was P${place}. Top three: ${top.join(', ')}. To call someone the best, compare the whole field first.`
}

/** Direct record of one driver against another. Races count when both finished. */
function headToHead(rounds: RoundResult[], a: string, b: string) {
  const out = { quali: { won: 0, total: 0 }, race: { won: 0, total: 0 } }
  for (const entry of rounds) {
    const quali = [a, b].map((code) => entry.qualifyingResults.find((result) => result.driverCode === code))
    const race = [a, b].map((code) => entry.results.find((result) => result.driverCode === code))
    if (quali[0] && quali[1]) {
      out.quali.total += 1
      if (quali[0].position < quali[1].position) out.quali.won += 1
    }
    if (race[0] && race[1] && finished(race[0]) && finished(race[1])) {
      out.race.total += 1
      if (race[0].position < race[1].position) out.race.won += 1
    }
  }
  return out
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
      const mates = new Set<string>()
      const mateQualifying: number[] = []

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
        if (mate) mates.add(mate.driverCode)
        if (ownQuali && mateQuali) {
          // Drivers who set no time are stored with a placeholder position.
          if (mateQuali.position > 0 && mateQuali.position < 100) mateQualifying.push(mateQuali.position)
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
        code,
        teamId,
        points,
        wins: results.filter((result) => result.position === 1).length,
        poles,
        podiums: results.filter((result) => result.position <= 3).length,
        starts: results.filter(started).length,
        dnfs: results.filter((result) => status(result) === 'DNF').length,
        finish: round(mean(results.filter(finished).map((result) => result.position)), 1),
        qualifying: round(mean(qualifying), 1),
        quali,
        gap: median(gaps),
        race,
        mates: Array.from(mates).map(driverLabel).join(' and '),
        mateQualifying: round(mean(mateQualifying), 1),
        share: teamPoints ? Math.round((points / teamPoints) * 100) : null,
      }
    })
    .sort((a, b) => b.points - a.points)

  if (!rows.length) throw new ToolInputError(`${wanted.map(driverLabel).join(', ')} did not race in ${span}.`)
  type Row = (typeof rows)[number]
  const record = (value: { won: number; total: number }) => {
    if (!value.total) return null
    const lost = value.total - value.won
    return `${value.won > lost ? 'won' : value.won < lost ? 'lost' : 'tied'} ${value.won}-${lost}`
  }
  const pace = (gap: number | null) => (gap === null ? null : `${Math.abs(gap).toFixed(3)}s ${gap < 0 ? 'faster' : 'slower'}`)
  /** Who beat whom, in a sentence: read from a table column, the model often flips it. */
  const againstMate = (row: Row) => {
    const part = (what: string, value: { won: number; total: number }) => {
      const text = record(value)
      return text && `${text.split(' ')[0]} ${what} ${text.split(' ')[1]}`
    }
    const parts = [part('qualifying', row.quali), part('races', row.race), row.gap !== null && `typically ${pace(row.gap)} in qualifying`]
    const averages = wanted.length > 0 && row.qualifying !== null && row.mateQualifying !== null && `average qualifying position ${row.qualifying} to ${row.mateQualifying}`
    return `${driverLabel(row.code)} against ${row.mates}: ${[...parts, averages].filter(Boolean).join(', ')}.`
  }
  // Short stints say little, so the summary needs a real sample.
  const MIN_MEETINGS = 8
  const judged = rows.filter((row) => row.quali.total >= MIN_MEETINGS && row.race.total >= MIN_MEETINGS)
  const names = (list: Row[]) => list.map((row) => driverLabel(row.code)).join(', ') || 'nobody'
  const beat = judged.filter((row) => row.quali.won * 2 > row.quali.total && row.race.won * 2 > row.race.total)
  const lost = judged.filter((row) => row.quali.won * 2 < row.quali.total && row.race.won * 2 < row.race.total)
  const versus: Metric<Row>[] = [
    { name: 'points', value: (row) => row.points, better: 'higher' },
    { name: 'wins', value: (row) => row.wins, better: 'higher' },
    { name: 'poles', value: (row) => row.poles, better: 'higher' },
    { name: 'podiums', value: (row) => row.podiums, better: 'higher' },
    { name: 'fewer DNFs', value: (row) => row.dnfs, better: 'lower' },
    { name: 'average finish', value: (row) => row.finish, better: 'lower' },
    { name: 'average qualifying position', value: (row) => row.qualifying, better: 'lower' },
    { name: "share of the team's points", value: (row) => row.share, better: 'higher', format: (value) => `${value}%` },
  ]
  const share = (value: { won: number; total: number }) => (value.total ? Math.round((value.won / value.total) * 100) : null)
  const field: Metric<Row>[] = [
    { name: 'Average qualifying position', value: (row) => row.qualifying, better: 'lower' },
    { name: 'Poles', value: (row) => row.poles, better: 'higher' },
    { name: 'Average finish', value: (row) => row.finish, better: 'lower' },
  ]
  const full = rows.filter((row) => row.starts * 2 >= rounds.length)
  const pointless = full.filter((row) => row.points === 0).sort((a, b) => (b.finish ?? 99) - (a.finish ?? 99))
  if (rows.length === 2) {
    const direct = headToHead(rounds, rows[0].code, rows[1].code)
    const won = (record: { won: number; total: number }) => (row: Row) => (row === rows[0] ? record.won : record.total - record.won)
    versus.push(
      { name: 'qualifying against each other', value: won(direct.quali), better: 'higher' },
      { name: 'races against each other when both finished', value: won(direct.race), better: 'higher' },
    )
    if (rows[0].teamId !== rows[1].teamId) {
      versus.push(
        { name: 'share of qualifying sessions won against their own teammates', value: (row) => share(row.quali), better: 'higher', format: (value) => `${value}%` },
        { name: 'share of races won against their own teammates', value: (row) => share(row.race), better: 'higher', format: (value) => `${value}%` },
      )
    } else {
      versus.push({ name: 'typical qualifying lap', value: (row) => row.gap, better: 'lower', format: (value) => pace(value)! })
    }
  }
  return [
    `Drivers, ${span}, in championship points order. Points include sprints; wins, podiums and DNFs are Grands Prix only.`,
    "share_% = the driver's own share of the team's points. avg_finish counts finishes only.",
    wanted.length === 1 ? await fieldLeaders(season, wanted[0]) : '',
    missing.length ? `Did not race in this span: ${missing.map(driverLabel).join(', ')}.` : '',
    table(
      ['driver', 'team', 'points', 'wins', 'poles', 'podiums', 'starts', 'DNFs', 'avg_finish', 'avg_quali', 'share_%'],
      rows.slice(0, 24).map((row) => [
        driverLabel(row.code), teamLabel(row.teamId, year), row.points, row.wins, row.poles, row.podiums, row.starts, row.dnfs,
        row.finish, row.qualifying, row.share,
      ]),
    ),
    "Against the teammate in the same car, the fairest measure of a driver. Each line is the first driver's own record; races count when both finished.",
    ...rows.filter((row) => row.mates).map(againstMate),
    ...(rows.length > 2 ? [] : rows.flatMap((row) =>
      beat.includes(row)
        ? [`${driverLabel(row.code)} beat the teammate in both, so on this record is not overrated.`]
        : lost.includes(row)
          ? [`${driverLabel(row.code)} lost to the teammate in both, so on this record the answer to "overrated?" is yes.`]
          : [])),
    ...(wanted.length ? [] : [
      ...rankLines(full, (row) => driverLabel(row.code), field).map((text) => text.split(', ').slice(0, 6).join(', ')),
      pointless.length ? `Scored no points all season, worst average finish first: ${pointless.map((row) => `${driverLabel(row.code)} ${row.finish}`).join(', ')}.` : '',
      `Beat the teammate in both qualifying and races (candidates for underrated), by points: ${names(beat)}.`,
      `Lost to the teammate in both qualifying and races (candidates for overrated), by points: ${names(lost)}.`,
      'Every other driver split the two or met the teammate too rarely to judge.',
    ]),
    ...(rows.length === 2 ? versusLines(rows[0], rows[1], (row) => driverLabel(row.code), versus) : []),
  ]
    .filter(Boolean)
    .join('\n')
}

const ROOKIE_MAX_EARLIER_STARTS = 5

/** Drivers in a first full season, worked out from starts in earlier seasons. */
export async function compareRookies(args: ToolArgs): Promise<string> {
  const year = resolveYear(args.year)
  const earlier = getAvailableCalendarYears().filter((item) => item < year)
  if (!earlier.length) throw new ToolInputError(`The data starts in ${year}, so it cannot tell who was a rookie that year.`)
  const starts = new Map<string, number>()
  for (const item of earlier) {
    for (const entry of (await loadSeason(item)).rounds) {
      for (const result of entry.results) {
        if (started(result)) starts.set(result.driverCode, (starts.get(result.driverCode) ?? 0) + 1)
      }
    }
  }
  const raced = (await loadSeason(year)).rounds.flatMap((entry) => entry.results.map((result) => result.driverCode))
  const rookies = Array.from(new Set(raced)).filter((code) => (starts.get(code) ?? 0) < ROOKIE_MAX_EARLIER_STARTS)
  if (!rookies.length) return `There were no rookies in ${year}.`
  const before = rookies.filter((code) => starts.get(code)).map((code) => `${driverLabel(code)} ${starts.get(code)}`)
  return [
    `The only rookies in ${year}: ${rookies.map(driverLabel).join(', ')}. Every other driver had raced before, so pick from these.`,
    before.length ? `Starts before ${year}: ${before.join(', ')}.` : '',
    await compareDriversSeason({ year, drivers: rookies }),
  ]
    .filter(Boolean)
    .join('\n')
}

/** The title race in sentences: who led when, the biggest lead, the final gap. */
export function titleStory(season: SeasonData): string[] {
  const spells: Array<{ code: string; from: number; to: number }> = []
  let biggest: { code: string; second: string; gap: number; round: number; name: string } | null = null
  for (const entry of season.rounds) {
    const [first, second] = entry.driverStandings
    if (!first) continue
    const last = spells[spells.length - 1]
    if (last?.code === first.driverCode) last.to = entry.round
    else spells.push({ code: first.driverCode, from: entry.round, to: entry.round })
    const gap = second ? first.points - second.points : 0
    if (second && (!biggest || gap > biggest.gap)) {
      biggest = { code: first.driverCode, second: second.driverCode, gap, round: entry.round, name: entry.trackName }
    }
  }
  const lines = [
    `The lead changed hands ${spells.length - 1} times${spells.length > 1 ? `, after rounds ${spells.slice(1).map((spell) => spell.from).join(' and ')}` : ''}.`,
    `Points leader: ${spells.map((spell) => `${driverLabel(spell.code)} ${spell.from === spell.to ? `after round ${spell.from}` : `after rounds ${spell.from} to ${spell.to}`}`).join(', then ')}. Nobody else led at any point.`,
  ]
  if (biggest) {
    lines.push(`Biggest lead: ${driverLabel(biggest.code)} by ${biggest.gap} points over ${driverLabel(biggest.second)}, after round ${biggest.round} (${biggest.name}).`)
  }
  const never = (season.rounds[season.rounds.length - 1]?.driverStandings ?? [])
    .slice(0, 5)
    .filter((row) => !spells.some((spell) => spell.code === row.driverCode))
  if (never.length) lines.push(`Finished in the top five without ever leading: ${never.map((row) => driverLabel(row.driverCode)).join(', ')}.`)
  const final = season.rounds[season.rounds.length - 1]?.driverStandings.slice(0, 3) ?? []
  if (final.length > 1) {
    lines.push(
      `${season.isSeasonComplete ? 'Final' : 'Current'} standings: ${final.map((row, index) => `${index + 1}. ${driverLabel(row.driverCode)} ${row.points}`).join(', ')}. ${driverLabel(final[0].driverCode)} ${season.isSeasonComplete ? 'won the title' : 'leads'} by ${final[0].points - final[1].points}.`,
    )
  }
  const contenders = (season.rounds[season.rounds.length - 1]?.driverStandings ?? []).slice(0, 5).map((row) => row.driverCode)
  const count = (test: (entry: RoundResult, code: string) => boolean) => (code: string) => season.rounds.filter((entry) => test(entry, code)).length
  lines.push(
    ...rankLines(contenders, driverLabel, [
      { name: 'Wins among the top five', value: count((entry, code) => entry.results.some((result) => result.driverCode === code && result.position === 1)), better: 'higher' },
      { name: 'Poles among the top five', value: count((entry, code) => entry.qualifyingResults.some((result) => result.driverCode === code && result.position === 1)), better: 'higher' },
      { name: 'Podiums among the top five', value: count((entry, code) => entry.results.some((result) => result.driverCode === code && result.position <= 3)), better: 'higher' },
    ]),
  )
  return lines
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
      first && second && `${second.driverCode} ${first.points - second.points} behind`,
    ]
  })
  const { driver, constructor: team } = season.champion
  const upcoming = (calendar?.rounds ?? []).filter((entry) => entry.status === 'upcoming').map((entry) => entry.name)
  return [
    `${year} season, ${season.completedRaces} of ${season.totalRaces} races done.`,
    driver && team
      ? `Champions: ${driverLabel(driver)} and ${teamLabel(team, year)}.`
      : 'No champion yet: the season is not finished.',
    ...titleStory(season),
    upcoming.length ? `Still to come: ${upcoming.join(', ')}.` : '',
    table(['round', 'race', 'location', 'sprint', 'winner', 'pole', 'fastest_lap', 'leader_after_race', 'second'], rows),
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
    'This result has no tyre, pit stop or strategy data. Call lap_times_and_strategy for that.',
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
    const direct = headToHead(rounds, a, b)
    const tally = (won: number, total: number) =>
      won * 2 === total ? `level at ${won}-${total - won}` : won * 2 > total ? `${driverLabel(a)} ahead ${won}-${total - won}` : `${driverLabel(b)} ahead ${total - won}-${won}`
    lines.push(`${driverLabel(a)} against ${driverLabel(b)}: qualifying, ${tally(direct.quali.won, direct.quali.total)}. Races both finished, ${tally(direct.race.won, direct.race.total)}.`)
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

