/**
 * Parquet data source: session data stored as a Hive-partitioned Parquet
 * dataset (written by scripts/etl/session_parquet.py) and queried with DuckDB.
 *
 *   {root}/{table}/year=2026/round=abu-dhabi/session=Q/data.parquet
 *
 * The root is either a local folder (PARQUET_DIR, default data/silver) or an
 * Azure Blob container path (PARQUET_BLOB_URL, e.g.
 * https://<account>.blob.core.windows.net/f1-data/silver). Blob files are
 * downloaded once into a local cache and revalidated by ETag, so a warm
 * container answers from disk. Auth uses the Container App's managed identity
 * (DefaultAzureCredential), or a SAS token if the URL carries one.
 *
 * Enable with DATA_SOURCE=parquet.
 */

import { promises as fs } from 'fs'
import os from 'os'
import path from 'path'
import type { DuckDBConnection } from '@duckdb/node-api'
import type { SessionPayload } from './sessionDataClient'

export const PARQUET_TABLES = [
  'sessions',
  'drivers',
  'laps',
  'corners',
  'qualifying_results',
  'race_results',
] as const
export type ParquetTable = (typeof PARQUET_TABLES)[number]

const YEAR_RE = /^\d{4}$/
const ROUND_RE = /^[a-z0-9][a-z0-9-]*$/
const SESSION_RE = /^(FP1|FP2|FP3|SQ|SS|Q|S|R)$/

// Keys a few older corner rows leave out; the converter stores them as null.
const OPTIONAL_CORNER_KEYS = ['cornerNumber', 'cornerType'] as const

export function isParquetEnabled(): boolean {
  return (process.env.DATA_SOURCE ?? '').toLowerCase() === 'parquet'
}

function blobBaseUrl(): string | null {
  const url = process.env.PARQUET_BLOB_URL
  return url && url.length > 0 ? url.replace(/\/$/, '') : null
}

// These folders are set at runtime and are never part of the build. The
// turbopackIgnore comments stop output tracing from copying the whole project
// into the standalone server because of them.
function localRoot(): string {
  return path.resolve(/* turbopackIgnore: true */ process.env.PARQUET_DIR || path.join(process.cwd(), 'data', 'silver'))
}

function cacheRoot(): string {
  return path.resolve(/* turbopackIgnore: true */ process.env.PARQUET_CACHE_DIR || path.join(os.tmpdir(), 'f1-parquet'))
}

function cacheTtlMs(): number {
  const seconds = Number(process.env.PARQUET_CACHE_TTL_SECONDS ?? 900)
  return Number.isFinite(seconds) && seconds >= 0 ? seconds * 1000 : 900_000
}

export function describeParquetSource(): string {
  return blobBaseUrl() ? `blob ${blobBaseUrl()!.split('?')[0]}` : `dir ${localRoot()}`
}

export type SessionRef = { year: number | string; round: string; session: string }

function partitionPath(table: ParquetTable, ref: SessionRef): string {
  const year = String(ref.year)
  const round = ref.round
  const session = ref.session.toUpperCase()
  if (!YEAR_RE.test(year) || !ROUND_RE.test(round) || !SESSION_RE.test(session)) {
    throw new ParquetNotFoundError(`Invalid session id ${year}/${round}/${session}`)
  }
  return `${table}/year=${year}/round=${round}/session=${session}/data.parquet`
}

export class ParquetNotFoundError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'ParquetNotFoundError'
  }
}

// ---------------------------------------------------------------------------
// Blob download cache

type BlobContainer = import('@azure/storage-blob').ContainerClient

let containerPromise: Promise<{ container: BlobContainer; prefix: string }> | null = null

async function getContainer() {
  if (!containerPromise) {
    containerPromise = (async () => {
      const { ContainerClient } = await import('@azure/storage-blob')
      const raw = blobBaseUrl()!
      const [base, sas] = raw.split('?')
      const url = new URL(base)
      const parts = url.pathname.replace(/^\//, '').split('/')
      // The Azurite emulator puts the account name first in the path.
      const accountInPath = ['127.0.0.1', 'localhost'].includes(url.hostname) ? `/${parts.shift()}` : ''
      const [containerName, ...prefixParts] = parts
      const containerUrl = `${url.origin}${accountInPath}/${containerName}${sas ? `?${sas}` : ''}`
      let container: BlobContainer
      if (sas) {
        container = new ContainerClient(containerUrl)
      } else {
        const { DefaultAzureCredential } = await import('@azure/identity')
        container = new ContainerClient(containerUrl, new DefaultAzureCredential())
      }
      return { container, prefix: prefixParts.filter(Boolean).join('/') }
    })()
    containerPromise.catch(() => {
      containerPromise = null
    })
  }
  return containerPromise
}

const inflight = new Map<string, Promise<string>>()

async function statOrNull(file: string) {
  try {
    return await fs.stat(file)
  } catch {
    return null
  }
}

async function downloadToCache(
  rel: string,
  ttlMs = cacheTtlMs(),
  blobName = (prefix: string) => (prefix ? `${prefix}/${rel}` : rel),
): Promise<string> {
  const dest = path.join(cacheRoot(), rel)
  const etagFile = `${dest}.etag`
  const stat = await statOrNull(dest)
  if (stat && Date.now() - stat.mtimeMs < ttlMs) {
    return dest
  }

  const { container, prefix } = await getContainer()
  const blob = container.getBlobClient(blobName(prefix))

  if (stat) {
    // Cached but stale: a HEAD request is enough when nothing changed.
    try {
      const [props, oldEtag] = await Promise.all([
        blob.getProperties(),
        fs.readFile(etagFile, 'utf8').catch(() => ''),
      ])
      if (props.etag && props.etag === oldEtag) {
        const now = new Date()
        await fs.utimes(dest, now, now)
        return dest
      }
    } catch (error) {
      if (isNotFound(error)) throw new ParquetNotFoundError(`No Parquet file at ${rel}`)
      // Storage hiccup: serve the stale copy rather than fail the page.
      console.warn(`[parquet] Revalidating ${rel} failed, using cached copy:`, errorText(error))
      return dest
    }
  }

  await fs.mkdir(path.dirname(dest), { recursive: true })
  const tmp = `${dest}.${process.pid}.${Date.now()}.tmp`
  try {
    const response = await blob.downloadToFile(tmp)
    await fs.rename(tmp, dest)
    if (response.etag) await fs.writeFile(etagFile, response.etag)
  } catch (error) {
    await fs.rm(tmp, { force: true })
    if (isNotFound(error)) throw new ParquetNotFoundError(`No Parquet file at ${rel}`)
    throw error
  }
  return dest
}

function isNotFound(error: unknown): boolean {
  const status = (error as { statusCode?: number })?.statusCode
  return status === 404
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

/** Absolute local path of a dataset file, downloading it from Blob first when needed. */
async function resolveFile(rel: string): Promise<string> {
  if (!blobBaseUrl()) {
    const file = path.join(/* turbopackIgnore: true */ localRoot(), rel)
    if (!(await statOrNull(file))) throw new ParquetNotFoundError(`No Parquet file at ${file}`)
    return file
  }
  let pending = inflight.get(rel)
  if (!pending) {
    pending = downloadToCache(rel).finally(() => inflight.delete(rel))
    inflight.set(rel, pending)
  }
  return pending
}

const PREDICTIONS_INDEX = 'predictions/index.json'
const PREDICTIONS_TTL_MS = 60_000

/**
 * The live predictions index, written by scripts/analytics/live_predictions.py.
 * The predictions layer sits next to silver. Null when nothing is published.
 */
export async function readPredictionsIndex(): Promise<string | null> {
  try {
    const file = blobBaseUrl()
      ? await downloadToCache(PREDICTIONS_INDEX, PREDICTIONS_TTL_MS, (prefix) =>
          [...prefix.split('/').slice(0, -1), PREDICTIONS_INDEX].join('/'),
        )
      : path.join(/* turbopackIgnore: true */ localRoot(), '..', PREDICTIONS_INDEX)
    return await fs.readFile(file, 'utf8')
  } catch (error) {
    if (error instanceof ParquetNotFoundError || (error as NodeJS.ErrnoException)?.code === 'ENOENT') return null
    throw error
  }
}

// ---------------------------------------------------------------------------
// DuckDB

type DuckState = { connection: Promise<DuckDBConnection> }
const globalForDuck = globalThis as unknown as { __f1Duck?: DuckState }

async function getConnection(): Promise<DuckDBConnection> {
  if (!globalForDuck.__f1Duck) {
    const connection = (async () => {
      const { DuckDBInstance } = await import('@duckdb/node-api')
      // Small limits: the Container App has 1 GiB and also runs Next.js.
      const instance = await DuckDBInstance.create(':memory:', {
        threads: process.env.DUCKDB_THREADS || '2',
        memory_limit: process.env.DUCKDB_MEMORY_LIMIT || '256MB',
      })
      return instance.connect()
    })()
    globalForDuck.__f1Duck = { connection }
    connection.catch(() => {
      globalForDuck.__f1Duck = undefined
    })
  }
  return globalForDuck.__f1Duck.connection
}

function sqlString(value: string): string {
  return `'${value.replace(/'/g, "''")}'`
}

async function queryRows(sql: string): Promise<Record<string, unknown>[]> {
  const connection = await getConnection()
  const reader = await connection.runAndReadAll(sql)
  return reader.getRowObjectsJson() as Record<string, unknown>[]
}

async function readTable(
  table: ParquetTable,
  ref: SessionRef,
  where?: string,
): Promise<Record<string, unknown>[]> {
  const file = await resolveFile(partitionPath(table, ref))
  // hive_partitioning off: year/round/session are known already and would
  // otherwise come back as extra columns.
  return queryRows(
    `SELECT * FROM read_parquet(${sqlString(file)}, hive_partitioning = false)` +
      (where ? ` WHERE ${where}` : ''),
  )
}

// ---------------------------------------------------------------------------
// Session payload

export type ParquetSessionOptions = SessionRef & {
  driversFilter?: string[]
  /** Corner telemetry is most of the bytes; season aggregation skips it. */
  includeCorners?: boolean
  includeLaps?: boolean
}

function pick<T extends Record<string, unknown>>(obj: T, keys: unknown): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const key of (keys as string[]) ?? []) out[key] = obj[key]
  return out
}

/**
 * Rebuild the session.json payload for one session, the same shape the file
 * and database sources return. A driver filter is pushed down into the query.
 */
export async function loadSessionPayloadFromParquet(
  options: ParquetSessionOptions,
): Promise<SessionPayload> {
  const { driversFilter = [], includeCorners = true, includeLaps = true } = options
  const ref: SessionRef = {
    year: String(options.year),
    round: options.round,
    session: options.session.toUpperCase(),
  }
  const requested = Array.from(
    new Set(driversFilter.map((code) => code.trim().toUpperCase()).filter(Boolean)),
  )
  const driverWhere = (column: string) =>
    requested.length ? `${column} IN (${requested.map(sqlString).join(', ')})` : undefined

  const [sessionRows, drivers, laps, corners, qualifying, race] = await Promise.all([
    readTable('sessions', ref),
    readTable('drivers', ref, driverWhere('code')),
    includeLaps ? readTable('laps', ref, driverWhere('driver')) : Promise.resolve([]),
    includeCorners ? readTable('corners', ref, driverWhere('driver')) : Promise.resolve([]),
    readTable('qualifying_results', ref),
    readTable('race_results', ref),
  ])

  const s = sessionRows[0]
  if (!s) throw new ParquetNotFoundError(`Empty sessions file for ${ref.year}/${ref.round}/${ref.session}`)

  const event = s.event == null ? null : pick(s.event as Record<string, unknown>, s.eventKeys)
  const metaValues: Record<string, unknown> = {
    year: Number(ref.year),
    round: ref.round,
    session: ref.session,
    generatedAt: s.generatedAt,
    requestedDrivers: s.requestedDrivers,
    status: s.status,
    totalLapCount: s.totalLapCount,
    validLapCount: s.validLapCount,
    outlierLapCount: s.outlierLapCount,
    event,
    availableDrivers: s.availableDrivers,
  }
  let meta = pick(metaValues, s.metaKeys)

  const cornersByDriver: Record<string, unknown[]> = {}
  for (const row of corners) {
    const { driver, ...rest } = row
    for (const key of OPTIONAL_CORNER_KEYS) {
      if (rest[key] === null) delete rest[key]
    }
    ;(cornersByDriver[driver as string] ??= []).push(rest)
  }

  const notes: string[] = Array.isArray(s.notes) ? [...(s.notes as string[])] : []
  if (requested.length) {
    const found = new Set(drivers.map((d) => d.code as string))
    const missing = requested.filter((code) => !found.has(code))
    meta = {
      ...meta,
      requestedDrivers: requested,
      filteredDrivers: requested.filter((code) => found.has(code)),
      missingDrivers: missing,
    }
    if (missing.length) notes.push(`Drivers not found in dataset: ${missing.join(', ')}`)
    if (!found.size) notes.push('No drivers matched the current filter.')
  }

  const values: Record<string, unknown> = {
    meta,
    drivers: Object.fromEntries(drivers.map((d) => [d.code as string, d])),
    laps,
    corners: cornersByDriver,
    notes,
    qualifyingBoundaries: s.qualifyingBoundaries,
    raceResults: race,
    qualifyingResults: qualifying,
  }
  const keys = (s.payloadKeys as string[]) ?? Object.keys(values)
  const payload: Record<string, unknown> = {}
  for (const key of keys) payload[key] = values[key]
  // Filtered responses always carry notes and corners, like the file source.
  if (requested.length) payload.notes = notes
  if (!('corners' in payload)) payload.corners = {}
  return payload as unknown as SessionPayload
}
