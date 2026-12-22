/**
 * Helpers shared by the chatbot's data tools: turning what a person (or the
 * model) typed into ids, and printing rows compactly to save tokens.
 */

import { getAvailableCalendarYears, getCalendarForYear, type CalendarRound } from '../../calendarData'
import { getDriverName, getSeasonTeams, getSupportedSeasonYears, getTeamById } from '../../seasonMetadata'
import { loadSeasonDataFromCache } from '../../seasonCache'
import type { SeasonData } from '../../seasonTypes'
import { resolveTrackKey } from '../../trackVenue'
import tracksJson from '../../../public/data/tracks.json'

/** Arguments as the model sent them. Tools check every value they use. */
export type ToolArgs = Record<string, unknown>

/** A problem the model can fix or explain, such as an unknown driver. */
export class ToolInputError extends Error {}

type Cell = string | number | null | undefined

/** Pipe separated table. Costs far fewer tokens than JSON with repeated keys. */
export function table(headers: string[], rows: Cell[][]): string {
  const cell = (value: Cell) => (value === null || value === undefined || value === '' ? '-' : String(value))
  return [headers.join('|'), ...rows.map((row) => row.map(cell).join('|'))].join('\n')
}

export function round(value: number | null | undefined, digits = 2): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? Number(value.toFixed(digits)) : null
}

export function signed(value: number | null | undefined, digits = 2): string | null {
  const rounded = round(value, digits)
  return rounded === null ? null : `${rounded > 0 ? '+' : ''}${rounded}`
}

export function mean(values: number[]): number | null {
  return values.length ? values.reduce((a, b) => a + b, 0) / values.length : null
}

export function median(values: number[]): number | null {
  if (!values.length) return null
  const sorted = [...values].sort((a, b) => a - b)
  const mid = Math.floor(sorted.length / 2)
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2
}

/** Seconds as m:ss.mmm, the way lap times are written. */
export function lapTime(seconds: number | null | undefined): string | null {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds <= 0) return null
  const ms = Math.round(seconds * 1000)
  const minutes = Math.floor(ms / 60000)
  const rest = ((ms % 60000) / 1000).toFixed(3)
  return minutes ? `${minutes}:${rest.padStart(6, '0')}` : rest
}

function normalize(value: string): string {
  return value
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ')
    .trim()
}

export function latestSeason(): number {
  const years = getAvailableCalendarYears().filter((year) =>
    getCalendarForYear(year)?.rounds.some((entry) => entry.status === 'completed'),
  )
  return years[years.length - 1]
}

export function resolveYear(input: unknown): number {
  if (input === undefined || input === null || input === '') return latestSeason()
  const year = Number(input)
  const years = getAvailableCalendarYears()
  if (!years.includes(year)) {
    throw new ToolInputError(`No data for ${String(input)}. Seasons with data: ${years.join(', ')}.`)
  }
  return year
}

export async function loadSeason(year: number): Promise<SeasonData> {
  const season = await loadSeasonDataFromCache(year)
  if (!season) throw new ToolInputError(`No season results for ${year}.`)
  return season
}

// Names people use that are not in the calendar's id, name, location or country.
const CIRCUIT_ALIASES: Record<string, string[]> = {
  australia: ['albert park'],
  'united-states': ['cota', 'circuit of the americas', 'usa', 'us', 'texas'],
  brazil: ['interlagos'],
  'great-britain': ['britain', 'uk', 'england'],
  belgium: ['spa'],
  austria: ['red bull ring'],
  hungary: ['hungaroring'],
  'abu-dhabi': ['yas marina'],
  'las-vegas': ['vegas'],
  'saudi-arabia': ['saudi'],
  netherlands: ['holland'],
  mexico: ['hermanos rodriguez'],
  madrid: ['madring'],
  qatar: ['losail'],
  'emilia-romagna': ['imola'],
}

/** Id of the circuit a round ran on, which can differ from the round's own id. */
export function trackKey(year: number, roundId: string): string {
  return resolveTrackKey(tracksJson, roundId, year)
}

/** Number of official turns, or null when the circuit has no map. */
export function turnCount(year: number, roundId: string): number | null {
  const tracks = tracksJson.tracks as Record<string, { corners?: Array<{ number: number }> }>
  const corners = tracks[trackKey(year, roundId)]?.corners
  return corners?.length ? Math.max(...corners.map((corner) => corner.number)) : null
}

/** Windows sharing this many metres are read as one corner. */
const SHARED_WINDOW_M = 15

/**
 * Official turns grouped into the corners telemetry can tell apart. Where two
 * turns' windows overlap, such as a tight chicane, the slowest point of one can
 * be credited to the other, so they only mean something together.
 */
export function cornerGroups(year: number, roundId: string): number[][] {
  type Turn = { number: number; expectedDistanceRange?: { min: number; max: number } }
  const tracks = tracksJson.tracks as Record<string, { corners?: Turn[] }>
  const turns = [...(tracks[trackKey(year, roundId)]?.corners ?? [])].sort((a, b) => a.number - b.number)
  const groups: number[][] = []
  turns.forEach((turn, index) => {
    const before = turns[index - 1]?.expectedDistanceRange
    const own = turn.expectedDistanceRange
    if (before && own && before.max - own.min >= SHARED_WINDOW_M) groups[groups.length - 1].push(turn.number)
    else groups.push([turn.number])
  })
  return groups
}

function roundNames(year: number, entry: CalendarRound): string[] {
  const names = [entry.id, trackKey(year, entry.id), entry.name, entry.name.replace(/ Grand Prix$/i, ''), entry.location]
  return [...names, ...(CIRCUIT_ALIASES[entry.id] ?? [])].map(normalize)
}

export function findRound(year: number, input: unknown): CalendarRound | null {
  const rounds = getCalendarForYear(year)?.rounds ?? []
  const text = normalize(String(input ?? '')).replace(/ (grand prix|gp)$/, '')
  if (!text) return null
  if (text === 'last' || text === 'latest') {
    return [...rounds].reverse().find((entry) => entry.status === 'completed') ?? null
  }
  if (/^\d+$/.test(text)) return rounds.find((entry) => entry.round === Number(text)) ?? null

  const exact = rounds.find((entry) => roundNames(year, entry).includes(text))
  if (exact) return exact
  // A country works when it hosts one race that year ("Spain" is ambiguous in 2026).
  const byCountry = rounds.filter((entry) => normalize(entry.country ?? '') === text)
  if (byCountry.length === 1) return byCountry[0]
  const partial = rounds.filter((entry) =>
    roundNames(year, entry).some((name) => ` ${name} `.includes(` ${text} `) || ` ${text} `.includes(` ${name} `)),
  )
  return partial.length === 1 ? partial[0] : null
}

export function resolveRound(year: number, input: unknown): CalendarRound {
  const found = findRound(year, input)
  if (found) return found
  const list = (getCalendarForYear(year)?.rounds ?? []).map((entry) => `${entry.round} ${entry.id}`).join(', ')
  throw new ToolInputError(`"${String(input ?? '')}" does not match one ${year} round. Rounds: ${list}.`)
}

export function driverLabel(code: string): string {
  const name = getDriverName(code)
  return name ? `${name} (${code})` : code
}

export function teamLabel(teamId: string | null | undefined, year: number): string {
  if (!teamId) return '-'
  return getTeamById(teamId, year)?.shortName ?? teamId
}

function allDrivers(): Array<{ code: string; name: string }> {
  const byCode = new Map<string, string>()
  for (const year of getSupportedSeasonYears()) {
    for (const team of getSeasonTeams(year)) {
      for (const driver of team.drivers) byCode.set(driver.code, driver.name)
    }
  }
  return Array.from(byCode, ([code, name]) => ({ code, name }))
}

export function resolveDriver(input: unknown): string {
  const text = normalize(String(input ?? ''))
  const drivers = allDrivers()
  const byCode = drivers.find((driver) => driver.code.toLowerCase() === text)
  if (byCode) return byCode.code
  const matches = drivers.filter((driver) => {
    const name = normalize(driver.name)
    return name === text || name.split(' ').includes(text) || (text.length > 0 && text.split(' ').includes(name.split(' ').pop()!))
  })
  if (matches.length === 1) return matches[0].code
  throw new ToolInputError(
    matches.length
      ? `"${String(input)}" could be ${matches.map((driver) => driverLabel(driver.code)).join(' or ')}.`
      : `No driver "${String(input ?? '')}" in the 2024 onwards data.`,
  )
}

export function resolveDrivers(input: unknown): string[] {
  if (input === undefined || input === null) return []
  const list = Array.isArray(input) ? input : [input]
  return Array.from(new Set(list.filter((item) => String(item).trim()).map(resolveDriver)))
}

// Teams that changed name in 2026. People use either name for any year.
const RENAMED_TEAMS = [
  { until2025: 'stake', since2026: 'audi', names: ['sauber', 'kick sauber', 'stake', 'audi'] },
  { until2025: 'visa-rb', since2026: 'racing-bulls', names: ['rb', 'visa rb', 'vcarb', 'racing bulls'] },
]

export function resolveTeam(input: unknown, year: number): string {
  const text = normalize(String(input ?? '')).replace(/ f1( team)?$/, '')
  const renamed = RENAMED_TEAMS.find((team) => team.names.includes(text))
  if (renamed) return year >= 2026 ? renamed.since2026 : renamed.until2025
  const teams = getSeasonTeams(year)
  const names = (team: (typeof teams)[number]) => [team.id, team.name, team.shortName, ...team.aliases].map(normalize)
  const exact = teams.filter((team) => names(team).includes(text))
  const matches = exact.length ? exact : teams.filter((team) => names(team).some((name) => text && ` ${name} `.includes(` ${text} `)))
  if (matches.length === 1) return matches[0].id
  throw new ToolInputError(`"${String(input ?? '')}" does not match one ${year} team. Teams: ${teams.map((team) => team.shortName).join(', ')}.`)
}

/**
 * One thing two or more drivers or teams are compared on. The tools spell out
 * who is ahead, because the model misreads signs and "lower is better" columns.
 */
export type Metric<T> = {
  name: string
  value: (row: T) => number | null | undefined
  better: 'higher' | 'lower'
  /** Differences below this are reported as level. */
  tie?: number
  format?: (value: number) => string
}

const show = <T,>(metric: Metric<T>, value: number) => (metric.format ? metric.format(value) : String(value))

/** "Wins, best first: Mercedes 13, Red Bull and Ferrari 2 each". Equal values share a place. */
export function rankLines<T>(rows: T[], label: (row: T) => string, metrics: Metric<T>[]): string[] {
  return metrics.map((metric) => {
    const sorted = rows
      .flatMap((row) => {
        const value = metric.value(row)
        return typeof value === 'number' && Number.isFinite(value) ? [{ row, value }] : []
      })
      .sort((a, b) => (metric.better === 'higher' ? b.value - a.value : a.value - b.value))
    if (!sorted.length) return `${metric.name}: no reliable data.`
    const places: Array<{ text: string; names: string[] }> = []
    for (const { row, value } of sorted) {
      const text = show(metric, value)
      const last = places[places.length - 1]
      if (last?.text === text) last.names.push(label(row))
      else places.push({ text, names: [label(row)] })
    }
    const last = places[places.length - 1]
    if (places.length > 1 && last.names.length > 3) last.names = ['everyone else']
    return `${metric.name}, best first: ${places.map(({ text, names }) => `${names.join(' and ')} ${text}${names.length > 1 ? ' each' : ''}`).join(', ')}`
  })
}

/** Which of two is ahead on each metric, in words. */
export function versusLines<T>(a: T, b: T, label: (row: T) => string, metrics: Metric<T>[]): string[] {
  const ahead: [string[], string[]] = [[], []]
  const level: string[] = []
  for (const metric of metrics) {
    const [va, vb] = [metric.value(a), metric.value(b)]
    if (typeof va !== 'number' || typeof vb !== 'number') continue
    const gap = metric.better === 'higher' ? va - vb : vb - va
    if (Math.abs(gap) <= (metric.tie ?? 0)) {
      // No figures for a near tie: the model reads any difference as a lead.
      level.push(va === vb ? `${metric.name} (${show(metric, va)} each)` : metric.name)
      continue
    }
    const [winner, loser] = gap > 0 ? [va, vb] : [vb, va]
    ahead[gap > 0 ? 0 : 1].push(`${metric.name} (${show(metric, winner)} against ${show(metric, loser)})`)
  }
  return [
    `${label(a)} is better on: ${ahead[0].join('; ') || 'nothing here'}.`,
    `${label(b)} is better on: ${ahead[1].join('; ') || 'nothing here'}.`,
    level.length ? `Level, so neither is better on: ${level.join('; ')}.` : '',
  ].filter(Boolean)
}
