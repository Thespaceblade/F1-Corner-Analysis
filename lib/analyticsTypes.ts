// Shapes of the JSON written by scripts/analytics/build_analytics.py into public/data/analytics/.

export type SpeedClass = 'slow' | 'medium' | 'fast'

export type CornerZoneMeta = {
  zone: number
  distance: number
  speedClass: SpeedClass
  fieldMinSpeed: number
  fieldBraking: number
}

/** zone -> [entry speed, min speed, braking distance, min speed vs teammate] */
export type CornerDriver = {
  driver: string
  team: string
  lapTime: number
  zones: Record<string, [number | null, number | null, number | null, number | null]>
}

export type CornerSession = {
  round: string
  roundNumber: number
  event: string
  zones: CornerZoneMeta[]
  drivers: CornerDriver[]
}

export type DriverProfile = {
  driver: string
  team: string
  speedClass: SpeedClass
  zones: number
  minSpeedVsField: number | null
  brakingVsField: number | null
  minSpeedVsMate: number | null
  brakingVsMate: number | null
  minSpeedVsMateSe: number | null
}

export type CornersFile = {
  year: number
  sessions: CornerSession[]
  profiles: DriverProfile[]
}

export type TyresFile = {
  fuelEffectSPerLap: number
  curves: Array<{ year: number; compound: string; tyreLife: number; median: number; p25: number; p75: number; n: number }>
  byCompound: Array<{ year: number; compound: string; slope: number; stints: number }>
  byRace: Array<{ year: number; roundNumber: number; event: string; compound: string; slope: number; stints: number }>
  teams: Array<{ year: number; team: string; stints: number; slope: number; relSlope: number }>
}

export type MethodMetrics = {
  maePct: number
  rmsePct: number
  maeSeconds: number
  spearman: number
  poleHitRate: number
  top10Overlap: number
}

export type PaceModelFile = {
  target: string
  model: string
  validation: string
  baselines: Record<string, string>
  metrics: { testEvents: number; testRows: number; model: MethodMetrics; lastEvent: MethodMetrics; teamForm: MethodMetrics }
  perEvent: Array<{
    order: number
    year: number
    roundNumber: number
    event: string
    modelMae: number
    lastEventMae: number
    teamFormMae: number
    modelSpearman: number
    teamFormSpearman: number
  }>
  importance: Array<{ feature: string; label: string; importance: number; std: number }>
  predictions: Array<{
    year: number
    roundNumber: number
    event: string
    driver: string
    team: string
    gapPct: number
    predModel: number
    predLastEvent: number
    predTeamForm: number
  }>
}

// Shapes of predictions/index.json, written by scripts/analytics/live_predictions.py.

export type LiveMethodScore = { maePct: number; spearman: number; poleHit: boolean; top10: number }
export type LiveMethodSummary = { maePct: number; spearman: number; poleHits: number; top10: number }
export type LiveMethod = 'model' | 'teamForm' | 'lastEvent'

export type LiveWeekend = {
  year: number
  roundNumber: number
  round: string
  event: string
  sessions: Record<string, { key: number; start: string; end: string }>
}

export type LiveRound = {
  year: number
  round: string
  roundNumber: number
  event: string
  stage: 'early' | 'final'
  inputs: string[]
  storedAt: string
  qualifyingStart: string
  runUrl: string | null
  trainedOn: { events: number; rows: number; lastEvent: string }
  predictions: Array<{ position: number; driver: string; team: string; gapPct: number; teamForm: number; lastEvent: number }>
  score:
    | ({ scoredAt: string; pole: string; driversScored: number; actual: Array<{ driver: string; position: number | null; gapPct: number }> } &
        Record<LiveMethod, LiveMethodScore>)
    | null
}

export type LivePredictions = {
  updatedAt: string | null
  schedule: LiveWeekend[]
  seasons: Record<string, { events: number } & Record<LiveMethod, LiveMethodSummary>>
  rounds: LiveRound[]
}

export async function fetchLivePredictions(): Promise<LivePredictions> {
  const res = await fetch('/api/predictions')
  if (!res.ok) throw new Error(`Could not load the predictions (${res.status})`)
  return (await res.json()) as LivePredictions
}

export async function fetchAnalytics<T>(file: string): Promise<T> {
  const res = await fetch(`/data/analytics/${file}`)
  if (!res.ok) throw new Error(`Could not load ${file} (${res.status})`)
  return (await res.json()) as T
}
