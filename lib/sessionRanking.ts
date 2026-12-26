import type { SessionPayload } from './sessionDataClient'

/** Drivers in finishing order for a session, or [] when it has no official results. */
export function getClassifiedDrivers(
  sessionData: Pick<SessionPayload, 'qualifyingResults' | 'raceResults'> | null | undefined,
  session: string,
): string[] {
  const isQualifying = session === 'Q' || session === 'SQ'
  const results = isQualifying ? sessionData?.qualifyingResults : sessionData?.raceResults

  return [...(results ?? [])]
    .filter((result) => result.driverCode && result.position != null && result.position > 0)
    .sort((a, b) => (a.position ?? 999) - (b.position ?? 999))
    .map((result) => result.driverCode.toUpperCase())
}
