/** Tools over the files the Analysis page uses (public/data/analytics). */

import { promises as fs } from 'fs'
import path from 'path'
import type { DriverProfile, CornersFile, PaceModelFile, SpeedClass, TyresFile } from '../../analyticsTypes'
import { getTeamIdFromName } from '../../seasonMetadata'
import { driverLabel, median, resolveDrivers, resolveRound, resolveYear, round, signed, table, ToolInputError, type ToolArgs } from './shared'

async function readAnalytics<T>(file: string): Promise<T | null> {
  try {
    return JSON.parse(await fs.readFile(path.join(process.cwd(), 'public', 'data', 'analytics', file), 'utf8')) as T
  } catch (error) {
    console.warn(`[chat] ${file} is not readable:`, error instanceof Error ? error.message : error)
    return null
  }
}

const SPEED_CLASSES: SpeedClass[] = ['slow', 'medium', 'fast']

const MAX_TYPICAL_MATE_GAP_KMH = 3
const MIN_ZONES = 20

/**
 * Speed classes whose numbers hold up. Teammates share a car, so when they are
 * typically several km/h apart over a season the corners were misread.
 */
export function reliableClasses(profiles: DriverProfile[]): SpeedClass[] {
  return SPEED_CLASSES.filter((key) => {
    const gaps = profiles.flatMap((row) => (row.speedClass === key && row.zones >= MIN_ZONES && row.minSpeedVsMate !== null ? Math.abs(row.minSpeedVsMate) : []))
    return (median(gaps) ?? 0) <= MAX_TYPICAL_MATE_GAP_KMH
  })
}

/** Average minimum corner speed vs the field per team, weighted by corners measured. */
export async function teamCornering(year: number): Promise<Map<string, Partial<Record<SpeedClass, number>>>> {
  const file = await readAnalytics<CornersFile>(`corners-${year}.json`)
  const totals = new Map<string, Record<SpeedClass, { sum: number; n: number }>>()
  const usable = reliableClasses(file?.profiles ?? [])
  for (const profile of file?.profiles ?? []) {
    if (!usable.includes(profile.speedClass)) continue
    const teamId = getTeamIdFromName(profile.team, year)
    if (!teamId || profile.minSpeedVsField === null) continue
    if (!totals.has(teamId)) {
      totals.set(teamId, { slow: { sum: 0, n: 0 }, medium: { sum: 0, n: 0 }, fast: { sum: 0, n: 0 } })
    }
    const bucket = totals.get(teamId)![profile.speedClass]
    bucket.sum += profile.minSpeedVsField * profile.zones
    bucket.n += profile.zones
  }
  const out = new Map<string, Partial<Record<SpeedClass, number>>>()
  for (const [teamId, classes] of totals) {
    out.set(teamId, Object.fromEntries(SPEED_CLASSES.filter((key) => classes[key].n).map((key) => [key, classes[key].sum / classes[key].n])))
  }
  return out
}

export async function teamTyreWear(year: number): Promise<Map<string, number>> {
  const file = await readAnalytics<TyresFile>('tyres.json')
  const out = new Map<string, number>()
  for (const row of file?.teams ?? []) {
    // The pace code groups the Sauber and Audi years under one name.
    const teamId = row.year === year ? getTeamIdFromName(row.team.replace('Sauber / Audi', year >= 2026 ? 'Audi' : 'Kick Sauber'), year) : null
    if (teamId) out.set(teamId, row.relSlope)
  }
  return out
}

export async function corneringStyle(args: ToolArgs): Promise<string> {
  const year = resolveYear(args.year)
  const file = await readAnalytics<CornersFile>(`corners-${year}.json`)
  if (!file) throw new ToolInputError(`No cornering analysis for ${year}.`)
  const wanted = resolveDrivers(args.drivers)
  const codes = Array.from(new Set(file.profiles.map((profile) => profile.driver))).filter(
    (code) => !wanted.length || wanted.includes(code),
  )
  if (!codes.length) throw new ToolInputError(`No cornering analysis for ${wanted.map(driverLabel).join(', ')} in ${year}.`)
  const usable = reliableClasses(file.profiles)
  const unusable = SPEED_CLASSES.filter((key) => !usable.includes(key))
  const rows = codes.map((code) => {
    const own = SPEED_CLASSES.map((key) => usable.includes(key) ? file.profiles.find((profile) => profile.driver === code && profile.speedClass === key) : undefined)
    return [
      driverLabel(code),
      own.find(Boolean)?.team,
      ...own.map((profile) => signed(profile?.minSpeedVsField, 1)),
      ...own.map((profile) => signed(profile?.minSpeedVsMate, 1)),
      ...own.map((profile) => signed(profile?.brakingVsMate, 1)),
    ]
  })
  return [
    `Cornering in ${year} qualifying, every driver's fastest laps, by corner speed class.`,
    'field = minimum speed vs field in km/h (mostly the car). mate = minimum speed vs teammate in km/h (mostly the driver). brake = braking distance vs teammate in m (negative = brakes later). Teammate gaps under about 1 km/h are noise.',
    ...(unusable.length ? [`The ${year} readings for ${unusable.join(' and ')} corners are not reliable, so they are left out. Say so if asked.`] : []),
    table(
      ['driver', 'team', 'field_slow', 'field_med', 'field_fast', 'mate_slow', 'mate_med', 'mate_fast', 'brake_slow', 'brake_med', 'brake_fast'],
      rows,
    ),
  ].join('\n')
}

export async function tyreWear(args: ToolArgs): Promise<string> {
  const year = resolveYear(args.year)
  const file = await readAnalytics<TyresFile>('tyres.json')
  if (!file) throw new ToolInputError('Tyre analysis is not available.')
  const intro = 'Tyre degradation from green flag race laps, fuel corrected, in seconds lost per lap of tyre age. This is how fast a tyre loses time. It has no stint lengths, so it cannot say which tyre lasted longest; say that and give the wear rate instead.'
  if (args.round) {
    const info = resolveRound(year, args.round)
    const rows = file.byRace.filter((row) => row.year === year && row.roundNumber === info.round)
    if (!rows.length) throw new ToolInputError(`No tyre fit for the ${year} ${info.name} (often a wet race).`)
    return [`${intro} ${year} ${info.name}.`, table(['compound', 's_per_lap', 'stints'], rows.map((row) => [row.compound, round(row.slope, 3), row.stints]))].join('\n')
  }
  const teams = file.teams.filter((row) => row.year === year).sort((a, b) => a.relSlope - b.relSlope)
  const races = file.byRace.filter((row) => row.year === year && row.stints >= 5).sort((a, b) => b.slope - a.slope).slice(0, 6)
  return [
    `${intro} ${year}.`,
    table(['compound', 's_per_lap', 'stints'], file.byCompound.filter((row) => row.year === year).map((row) => [row.compound, round(row.slope, 3), row.stints])),
    'Teams vs rivals in the same race on the same compound (negative = easier on tyres). Differences under 0.005 are small:',
    table(['team', 'vs_rivals', 'stints'], teams.map((row) => [row.team, signed(row.relSlope, 4), row.stints])),
    'Highest wear races:',
    table(['race', 'compound', 's_per_lap'], races.map((row) => [row.event, row.compound, round(row.slope, 3)])),
  ].join('\n')
}

export async function qualifyingModel(args: ToolArgs): Promise<string> {
  const file = await readAnalytics<PaceModelFile>('pace-model.json')
  if (!file) throw new ToolInputError('The pace model results are not available.')
  const { model, teamForm, lastEvent } = file.metrics
  const lines = [
    `This site's qualifying pace model. Predicts: ${file.target}. ${file.model}. ${file.validation}`,
    `Average error over ${file.metrics.testEvents} weekends: model ${round(model.maePct, 2)}%, team form baseline ${round(teamForm.maePct, 2)}%, last event baseline ${round(lastEvent.maePct, 2)}%. Picked the pole sitter ${Math.round(model.poleHitRate * 100)}% of the time.`,
  ]
  if (args.round) {
    const year = resolveYear(args.year)
    const info = resolveRound(year, args.round)
    const rows = file.predictions
      .filter((row) => row.year === year && row.roundNumber === info.round)
      .sort((a, b) => a.predModel - b.predModel)
    if (!rows.length) throw new ToolInputError(`The model has no prediction for the ${year} ${info.name}.`)
    lines.push(
      `${year} ${info.name}, gap to pole in %:`,
      table(['driver', 'team', 'predicted', 'actual'], rows.map((row) => [row.driver, row.team, round(row.predModel, 2), round(row.gapPct, 2)])),
    )
  } else {
    lines.push('What it relies on most: ' + [...file.importance].sort((a, b) => b.importance - a.importance).slice(0, 6).map((row) => row.label).join(', ') + '.')
  }
  return lines.join('\n')
}
