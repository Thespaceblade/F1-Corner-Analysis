/**
 * Some rounds keep their name but run at another circuit for a season
 * (the 2026 Bahrain Grand Prix was held at Sepang). tracks.json lists those
 * under venueByYear: { [roundId]: { [year]: trackKey } }.
 */
export type VenueByYear = Record<string, Record<string, string>>

export function resolveTrackKey(
  data: { venueByYear?: VenueByYear } | null | undefined,
  roundId: string,
  year: number | null | undefined,
): string {
  if (!year) return roundId
  return data?.venueByYear?.[roundId]?.[String(year)] ?? roundId
}
