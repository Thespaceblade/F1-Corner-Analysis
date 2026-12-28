/**
 * Deployable precomputed season summaries.
 *
 * Adding up a season from session data is slow. These caches are small
 * (~100–200KB), committed with the repo, and ship in the app image.
 */

import { promises as fs } from 'fs'
import path from 'path'
import type { SeasonData } from './seasonTypes'

export function seasonCachePath(year: number): string {
  return path.join(process.cwd(), 'public', 'data', 'season-cache', `${year}.json`)
}

export async function loadSeasonDataFromCache(year: number): Promise<SeasonData | null> {
  try {
    const raw = await fs.readFile(seasonCachePath(year), 'utf-8')
    const data = JSON.parse(raw) as SeasonData
    if (!data || data.year !== year || !data.drivers || !data.rounds) {
      return null
    }
    return data
  } catch {
    return null
  }
}
