/**
 * Single session tools: lap times, stints and corner telemetry.
 * Loads through the same sources as /api/sessions (Parquet in production).
 */

import { promises as fs } from 'fs'
import path from 'path'
import type { CalendarRound } from '../../calendarData'
import { loadSessionPayloadFromDatabase } from '../../databaseData'
import { isDatabaseEnabled } from '../../db'
import { isParquetEnabled, loadSessionPayloadFromParquet, ParquetNotFoundError } from '../../parquetData'
import { fetchFromRemote, isRemoteDataEnabled } from '../../remoteData'
import type { CornerMetrics, SessionLap, SessionPayload } from '../../sessionDataClient'
import { loadSessionsIndexFromCache } from '../../sessionsIndexCache'
import {
  cornerGroups,
  driverLabel,
  lapTime,
  mean,
  median,
  rankLines,
  resolveDrivers,
  resolveRound,
  resolveYear,
  round,
  signed,
  table,
  ToolInputError,
  turnCount,
  type ToolArgs,
} from './shared'

const SESSION_NAMES: Record<string, string> = {
  Q: 'qualifying',
  R: 'race',
  SQ: 'sprint qualifying',
  S: 'sprint',
  FP1: 'practice 1',
  FP2: 'practice 2',
  FP3: 'practice 3',
}

type LoadOptions = { corners: boolean; drivers?: string[] }

async function loadPayload(year: number, roundId: string, session: string, options: LoadOptions): Promise<SessionPayload | null> {
  const drivers = options.drivers ?? []
  if (isRemoteDataEnabled()) {
    const query = drivers.length ? `?drivers=${drivers.join(',')}` : ''
    return fetchFromRemote<SessionPayload>(`/api/sessions/${year}/${roundId}/${session}${query}`)
  }
  if (isDatabaseEnabled()) {
    return loadSessionPayloadFromDatabase({ year, round: roundId, session, driversFilter: drivers })
  }
  if (isParquetEnabled()) {
    try {
      return await loadSessionPayloadFromParquet({ year, round: roundId, session, driversFilter: drivers, includeCorners: options.corners })
    } catch (error) {
      if (error instanceof ParquetNotFoundError) return null
      throw error
    }
  }
  try {
    const file = path.join(process.cwd(), 'public', 'data', 'sessions', String(year), roundId, session, 'session.json')
    return JSON.parse(await fs.readFile(file, 'utf8')) as SessionPayload
  } catch {
    return null
  }
}

async function openSession(args: ToolArgs, options: LoadOptions) {
  const year = resolveYear(args.year)
  if (!args.round) throw new ToolInputError('Give a race. For a whole season call compare_cars or cornering_style instead.')
  const info: CalendarRound = resolveRound(year, args.round)
  const session = String(args.session ?? 'Q').toUpperCase()
  const index = await loadSessionsIndexFromCache()
  const available = index?.years[String(year)]?.rounds.find((entry) => entry.id === info.id)?.sessions
  const name = `${year} ${info.name}`
  if (available && !available.includes(session)) {
    throw new ToolInputError(`No ${SESSION_NAMES[session] ?? session} data for the ${name}. Available: ${available.join(', ')}.`)
  }
  const payload = await loadPayload(year, info.id, session, options)
  if (!payload) throw new ToolInputError(`No ${SESSION_NAMES[session] ?? session} data for the ${name}.`)
  return { payload, session, turns: turnCount(year, info.id), groups: cornerGroups(year, info.id), title: `${name}, ${SESSION_NAMES[session] ?? session}` }
}

const isTimed = (lap: SessionLap): lap is SessionLap & { lapTimeSeconds: number; lapNumber: number } =>
  typeof lap.lapTimeSeconds === 'number' && lap.lapTimeSeconds > 0 && typeof lap.lapNumber === 'number'

function fastestLap(laps: SessionLap[]) {
  return laps.filter(isTimed).reduce<(SessionLap & { lapTimeSeconds: number; lapNumber: number }) | null>(
    (best, lap) => (!best || lap.lapTimeSeconds < best.lapTimeSeconds ? lap : best),
    null,
  )
}

function groupByDriver(laps: SessionLap[]): Map<string, SessionLap[]> {
  const out = new Map<string, SessionLap[]>()
  for (const lap of laps) {
    if (!out.has(lap.driver)) out.set(lap.driver, [])
    out.get(lap.driver)!.push(lap)
  }
  return out
}

/** "MEDIUM 1-24, HARD 25-58" */
function stints(laps: SessionLap[]): string {
  const out: Array<{ stint: number | null; compound: string; from: number; to: number }> = []
  const ordered = laps.filter((lap) => typeof lap.lapNumber === 'number').sort((a, b) => a.lapNumber! - b.lapNumber!)
  for (const lap of ordered) {
    const last = out[out.length - 1]
    const compound = lap.compound ?? 'UNKNOWN'
    if (last && last.stint === lap.stint && last.compound === compound) last.to = lap.lapNumber!
    else out.push({ stint: lap.stint, compound, from: lap.lapNumber!, to: lap.lapNumber! })
  }
  return out.map((entry) => `${entry.compound} ${entry.from}-${entry.to}`).join(', ')
}

export async function sessionPace(args: ToolArgs): Promise<string> {
  const { payload, session, title } = await openSession(args, { corners: false })
  const wanted = resolveDrivers(args.drivers)
  const isRace = session === 'R' || session === 'S'
  const rows = Array.from(groupByDriver(payload.laps ?? []))
    .map(([code, laps]) => {
      const best = fastestLap(laps)
      const pace = median(
        laps.filter((lap) => isTimed(lap) && lap.isValid !== false && (!lap.trackStatus || lap.trackStatus === '1')).map((lap) => lap.lapTimeSeconds!),
      )
      const sectors = [0, 1, 2].map((index) => {
        const times = laps.map((lap) => lap.sectorTimesSeconds?.[index]).filter((time): time is number => typeof time === 'number' && time > 0)
        return times.length ? round(Math.min(...times), 3) : null
      })
      return { code, best, pace, sectors, stints: isRace ? stints(laps) : best?.compound }
    })
    .filter((row) => row.best)
    .sort((a, b) => (isRace && a.pace && b.pace ? a.pace - b.pace : a.best!.lapTimeSeconds - b.best!.lapTimeSeconds))

  if (!rows.length) throw new ToolInputError(`No lap times for the ${title}.`)
  const shown = rows.filter((row) => !wanted.length || wanted.includes(row.code))
  const missing = wanted.filter((code) => !rows.some((row) => row.code === code))
  const results = payload.raceResults ?? []
  return [
    title,
    ...rankLines(rows.slice(0, 5), (row) => driverLabel(row.code), isRace
      ? [{ name: 'Race pace (median clean lap), top five', value: (row) => row.pace, better: 'lower', format: (value) => lapTime(value)! }]
      : []),
    ...rankLines(
      [...rows].sort((a, b) => a.best!.lapTimeSeconds - b.best!.lapTimeSeconds).slice(0, 5),
      (row) => driverLabel(row.code),
      [{ name: 'Fastest single lap, top five', value: (row) => row.best!.lapTimeSeconds, better: 'lower', format: (value) => lapTime(value)! }],
    ),
    `s1/s2/s3 are each driver's best sectors.${isRace ? ' median_pace is over clean green flag laps, not fuel or tyre corrected. The best race pace is the lowest median, whoever won. stints = tyre compound and the laps it was used; each new stint is a tyre change.' : ''}`,
    missing.length ? `No laps for ${missing.map(driverLabel).join(', ')}.` : '',
    table(
      ['driver', ...(isRace ? ['finish', 'median_pace'] : []), 'best_lap', 'on_lap', 's1', 's2', 's3', isRace ? 'stints' : 'tyre'],
      shown.map((row) => [
        driverLabel(row.code),
        ...(isRace ? [results.find((result) => result.driverCode === row.code)?.position, lapTime(row.pace)] : []),
        lapTime(row.best!.lapTimeSeconds),
        row.best!.lapNumber,
        ...row.sectors,
        row.stints,
      ]),
    ),
  ]
    .filter(Boolean)
    .join('\n')
}

type CornerPass = { min: number; entry: number; exit: number; braking: number; apex?: number }

/**
 * One reading per corner for a lap. Some corners are split into several
 * segments, so the slowest one is the corner itself.
 */
function cornersOnLap(records: CornerMetrics[], lapNumber: number): Map<number, CornerPass> {
  const out = new Map<number, CornerPass>()
  for (const record of records) {
    if (record.lapNumber !== lapNumber || typeof record.cornerNumber !== 'number') continue
    const min = record.minSpeed ?? record.apexSpeed
    const known = out.get(record.cornerNumber)
    if (min > 0 && (!known || min < known.min)) {
      out.set(record.cornerNumber, { min, entry: record.entrySpeed, exit: record.exitSpeed, braking: record.brakingDistance, apex: record.apexDistance })
    }
  }
  return out
}

// A real reading sits near where, and near how fast, the rest of the field took the corner.
const MAX_APEX_OFFSET_M = 60
const MAX_SPEED_OFFSET_KMH = 20
const MAX_SPEED_OFFSET_SHARE = 0.18
/** With this share of corners misread, the whole lap is out of step with the track. */
const MISALIGNED_SHARE = 0.25

/**
 * Remove misplaced readings, such as a straight measured as a corner, and every
 * reading of a lap with many of them. Changes the maps it is given.
 */
export function dropMisplaced(drivers: Array<Map<number, CornerPass>>): void {
  const numbers = Array.from(new Set(drivers.flatMap((corners) => Array.from(corners.keys()))))
  const usual = new Map(
    numbers.map((number) => {
      const passes = drivers.flatMap((corners) => corners.get(number) ?? [])
      return [number, { apex: median(passes.flatMap((pass) => pass.apex ?? [])), min: median(passes.map((pass) => pass.min))! }]
    }),
  )
  for (const corners of drivers) {
    const bad = Array.from(corners).filter(([number, pass]) => {
      const { apex, min } = usual.get(number)!
      const gap = Math.abs(pass.min - min)
      const misplaced = apex !== null && pass.apex !== undefined && Math.abs(pass.apex - apex) > MAX_APEX_OFFSET_M
      return misplaced || (gap > MAX_SPEED_OFFSET_KMH && gap > min * MAX_SPEED_OFFSET_SHARE)
    })
    if (bad.length >= corners.size * MISALIGNED_SHARE) corners.clear()
    else bad.forEach(([number]) => corners.delete(number))
  }
}

/** Join turns that telemetry cannot tell apart, under the number of the first. */
export function joinGroups(corners: Map<number, CornerPass>, groups: number[][]): Map<number, CornerPass> {
  const out = new Map(corners)
  for (const group of groups) {
    if (group.length < 2) continue
    const passes = group.flatMap((number) => corners.get(number) ?? [])
    group.forEach((number) => out.delete(number))
    if (passes.length) out.set(group[0], passes.reduce((slowest, pass) => (pass.min < slowest.min ? pass : slowest)))
  }
  return out
}

/** Each driver's corners on their fastest lap that has telemetry. */
export function fastestLapCorners(payload: SessionPayload): Map<string, { lap: SessionLap; corners: Map<number, CornerPass> }> {
  const out = new Map<string, { lap: SessionLap; corners: Map<number, CornerPass> }>()
  const laps = groupByDriver(payload.laps ?? [])
  for (const [code, records] of Object.entries(payload.corners ?? {})) {
    const withData = new Set(records.map((record) => record.lapNumber))
    const lap = fastestLap((laps.get(code) ?? []).filter((item) => item.lapNumber !== null && withData.has(item.lapNumber)))
    if (lap) out.set(code, { lap, corners: cornersOnLap(records, lap.lapNumber) })
  }
  return out
}

export async function cornerSpeeds(args: ToolArgs): Promise<string> {
  const wanted = resolveDrivers(args.drivers)
  const asked = args.corner ? Number(args.corner) : null
  // Always loads the field: it shows where a driver ranks and which readings are misplaced.
  const { payload, title, turns, groups } = await openSession(args, { corners: true })
  const byDriver = fastestLapCorners(payload)
  if (!byDriver.size) throw new ToolInputError(`No corner telemetry for the ${title}.`)
  // Sessions processed before the December 2026 corner fix number every detected
  // segment, so "corner 8" there is not Turn 8. No answer beats a wrong one.
  const highest = Math.max(...Array.from(byDriver.values()).flatMap((entry) => Array.from(entry.corners.keys())))
  if (turns && highest > turns) {
    throw new ToolInputError(`Corner data for the ${title} is not matched to official turn numbers yet, so it cannot be used.`)
  }
  dropMisplaced(Array.from(byDriver.values(), (entry) => entry.corners))
  for (const [code, entry] of byDriver) if (!entry.corners.size) byDriver.delete(code)
  for (const entry of byDriver.values()) entry.corners = joinGroups(entry.corners, groups)
  const groupOf = (number: number) => groups.find((group) => group.includes(number)) ?? [number]
  const name = (number: number) => groupOf(number).join('-')
  const corner = asked === null ? null : groupOf(asked)[0]
  const joined = groups.filter((group) => group.length > 1).map((group) => group.join('-'))
  const intro = `${title}, corner speeds in km/h on each driver's fastest lap. min = slowest point of the corner; a higher min means more speed carried through.${joined.length ? ` Turns too close together to separate are read as one: ${joined.join(', ')}.` : ''}`
  const missing = wanted.filter((code) => !byDriver.has(code))
  const missingLine = missing.length ? `No usable corner telemetry for ${missing.map(driverLabel).join(', ')}.` : ''

  if (corner) {
    const rows = Array.from(byDriver)
      .flatMap(([code, entry]) => {
        const pass = entry.corners.get(corner)
        return pass ? [{ code, pass, lap: entry.lap }] : []
      })
      .sort((a, b) => b.pass.min - a.pass.min)
    if (!rows.length) {
      const numbers = Array.from(new Set(Array.from(byDriver.values()).flatMap((entry) => Array.from(entry.corners.keys())))).sort((a, b) => a - b)
      throw new ToolInputError(`No data for corner ${name(corner)} at the ${title}. Corners with data: ${numbers.map(name).join(', ')}.`)
    }
    return [
      `${intro} Corner ${name(corner)}, fastest first.`,
      missingLine,
      table(
        ['rank', 'driver', 'min', 'entry', 'exit', 'braking_m', 'lap_time'],
        rows.map((row, index) => [index + 1, driverLabel(row.code), round(row.pass.min, 1), round(row.pass.entry, 1), round(row.pass.exit, 1), round(row.pass.braking, 0), lapTime(row.lap.lapTimeSeconds)]),
      ),
    ]
      .filter(Boolean)
      .join('\n')
  }

  const numbers = Array.from(new Set(Array.from(byDriver.values()).flatMap((entry) => Array.from(entry.corners.keys())))).sort((a, b) => a - b)
  const present = wanted.filter((code) => byDriver.has(code))
  if (present.length) {
    const minAt = (code: string, number: number) => byDriver.get(code)!.corners.get(number)?.min ?? null
    const pair = present.length === 2
    const diffs = numbers.flatMap((number) => {
      const [a, b] = present.map((code) => minAt(code, number))
      return pair && a !== null && b !== null ? [a - b] : []
    })
    const quicker = (a: number | null, b: number | null) => {
      if (a === null || b === null) return null
      const gap = round(Math.abs(a - b), 1)
      return gap ? `${present[a > b ? 0 : 1]} by ${gap}` : 'level'
    }
    return [
      intro,
      missingLine,
      `Laps: ${present.map((code) => `${driverLabel(code)} ${lapTime(byDriver.get(code)!.lap.lapTimeSeconds)}`).join(', ')}. A lap time also depends on the straights, so it is no proof of who was faster in corners.`,
      pair
        ? `${present[0]} carries more speed in ${diffs.filter((diff) => diff > 0).length} corners, ${present[1]} in ${diffs.filter((diff) => diff < 0).length}. On average ${present[(mean(diffs) ?? 0) >= 0 ? 0 : 1]} is ${round(Math.abs(mean(diffs) ?? 0), 1)} km/h faster.`
        : '',
      table(
        ['corner', ...present.map((code) => `${code}_min`), ...(pair ? ['faster_here'] : [])],
        numbers.map((number) => {
          const values = present.map((code) => minAt(code, number))
          return [name(number), ...values.map((value) => round(value, 1)), ...(pair ? [quicker(values[0], values[1])] : [])]
        }),
      ),
    ]
      .filter(Boolean)
      .join('\n')
  }
  if (wanted.length) throw new ToolInputError(missingLine)

  const medians = new Map(numbers.map((number) => [number, median(Array.from(byDriver.values()).flatMap((entry) => entry.corners.get(number)?.min ?? []))]))
  const overall = Array.from(byDriver)
    .map(([code, entry]) => ({ code, corners: entry.corners.size, gap: mean(Array.from(entry.corners, ([number, pass]) => pass.min - medians.get(number)!)) }))
    // A driver with several corners missing is not comparable.
    .filter((row) => row.corners >= numbers.length * 0.8)
  return [
    `${intro} Fastest three per corner.`,
    `${rankLines(overall, (row) => driverLabel(row.code), [{ name: 'Quickest through the corners overall (average gap to the field median)', value: (row) => row.gap, better: 'higher', format: (value) => `${signed(value, 1)} km/h` }])[0]}. This is the answer to who was quickest in the corners.`,
    table(
      ['corner', 'first', 'second', 'third', 'field_median'],
      numbers.map((number) => {
        const ranked = Array.from(byDriver)
          .flatMap(([code, entry]) => {
            const pass = entry.corners.get(number)
            return pass ? [{ code, min: pass.min }] : []
          })
          .sort((a, b) => b.min - a.min)
        const top = [0, 1, 2].map((index) => ranked[index] && `${driverLabel(ranked[index].code)} ${round(ranked[index].min, 1)}`)
        return [name(number), ...top, round(median(ranked.map((row) => row.min)), 1)]
      }),
    ),
  ].join('\n')
}

export async function sprintResults(args: ToolArgs): Promise<string> {
  const { payload, title } = await openSession({ ...args, session: 'S' }, { corners: false })
  return [
    title,
    table(
      ['pos', 'driver', 'team', 'grid', 'points', 'status'],
      (payload.raceResults ?? []).map((row) => [row.position, driverLabel(row.driverCode), row.teamName, row.gridPosition, row.points, row.status]),
    ),
  ].join('\n')
}
