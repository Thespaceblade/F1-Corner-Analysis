import type { RaceResultEntry } from './seasonTypes'

type RaceStatus = RaceResultEntry['status']

const DID_NOT_START = new Set(['dns', 'did not start', 'withdrew', 'withdrawn', 'did not qualify'])
const DISQUALIFIED = new Set(['dsq', 'disqualified', 'excluded'])
const FINISHED = new Set(['finished', 'lapped', 'unknown', ''])

/**
 * Map a source race status to the four the season stats use.
 *
 * FastF1 and Jolpica say "Lapped" or "+1 Lap" for a driver who took the flag
 * behind the leader, and "Retired" (or a cause such as "Engine") for one who
 * stopped. A missing status is not counted as a retirement.
 */
export function normalizeRaceStatus(raw: string | null | undefined): RaceStatus {
  const status = (raw ?? '').trim().toLowerCase()
  if (FINISHED.has(status) || /^\+\d+ laps?$/.test(status)) return 'Finished'
  if (DID_NOT_START.has(status)) return 'DNS'
  if (DISQUALIFIED.has(status)) return 'DSQ'
  return 'DNF'
}
