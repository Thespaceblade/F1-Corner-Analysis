/**
 * Picks the most recent completed grand prix for the home page.
 *
 * Reads the season calendars (kept current by the weekly ingest job), the
 * deployable sessions index and tracks.json. Runs on the server only, so the
 * 100 KB tracks.json never reaches the client bundle.
 */

import tracksData from '../public/data/tracks.json'
import sessionsIndex from '../public/data/sessions-index.json'
import { getAvailableCalendarYears, getCalendarForYear, type CalendarRound } from './calendarData'

export type LatestRaceCorner = {
  number: number
  type: 'slow' | 'medium' | 'fast'
  x: number
  y: number
}

export type LatestRace = {
  year: number
  round: number
  roundLabel: string
  trackId: string
  name: string
  shortName: string
  location: string
  svgFile: string
  corners: LatestRaceCorner[]
  hasQualifying: boolean
}

type TrackEntry = {
  svgFile?: string | null
  corners?: Array<{ number: number; type: string; x?: number; y?: number }>
}

type SessionsIndexShape = {
  years?: Record<string, { rounds?: Array<{ id: string; sessions?: string[] }> }>
}

const TRACKS = (tracksData as { tracks: Record<string, TrackEntry> }).tracks
const SESSIONS = sessionsIndex as SessionsIndexShape

function sessionsFor(year: number, trackId: string): string[] | null {
  const rounds = SESSIONS.years?.[String(year)]?.rounds
  if (!rounds) return null
  return rounds.find((r) => r.id === trackId)?.sessions ?? []
}

function toCorners(track: TrackEntry): LatestRaceCorner[] {
  return (track.corners ?? [])
    .filter(
      (c): c is { number: number; type: LatestRaceCorner['type']; x: number; y: number } =>
        typeof c.x === 'number' &&
        typeof c.y === 'number' &&
        (c.type === 'slow' || c.type === 'medium' || c.type === 'fast'),
    )
    .map(({ number, type, x, y }) => ({ number, type, x, y }))
}

function describe(year: number, round: CalendarRound, track: TrackEntry, sessions: string[]): LatestRace {
  const location = [round.location, round.country].filter(Boolean).join(' · ')
  return {
    year,
    round: round.round,
    roundLabel: `Round ${round.round}`,
    trackId: round.id,
    name: round.name,
    shortName: round.name.replace(/Grand Prix$/, 'GP'),
    location,
    svgFile: track.svgFile as string,
    corners: toCorners(track),
    hasQualifying: sessions.includes('Q'),
  }
}

/**
 * Latest round marked completed that has a race session on disk and a track
 * map to draw. Walks back through earlier rounds and seasons when the newest
 * round has no data yet (for example the Monday before the ingest PR merges).
 */
export function getLatestCompletedRace(): LatestRace | null {
  const years = getAvailableCalendarYears().sort((a, b) => b - a)
  for (const year of years) {
    const calendar = getCalendarForYear(year)
    if (!calendar) continue
    const rounds = [...calendar.rounds]
      .filter((r) => r.status === 'completed')
      .sort((a, b) => b.round - a.round)
    for (const round of rounds) {
      const track = TRACKS[round.id]
      if (!track?.svgFile) continue
      const sessions = sessionsFor(year, round.id)
      // No index for the year: trust the calendar rather than hide the card.
      if (sessions !== null && !sessions.includes('R')) continue
      return describe(year, round, track, sessions ?? ['Q', 'R'])
    }
  }
  return null
}
