'use client'

import React, { useEffect, useMemo, useState } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { CornersFile, CornerSession, SpeedClass, fetchAnalytics } from '../../lib/analyticsTypes'
import {
  DIVERGE_NEG, DIVERGE_POS, GRID, LoadState, Note, SERIES_A, SERIES_B, Section, Select, TEXT_SECONDARY, TableToggle,
  TooltipBox, axisProps, fmt,
} from './shared'
import CustomSelect from '../CustomSelect'
import DriverAvatar from '../formatting/DriverAvatar'
import { DriverTick } from '../formatting/DriverChartParts'

const SPEED_CLASS_LABEL: Record<SpeedClass, string> = {
  slow: 'Slow corners (under 120 km/h)',
  medium: 'Medium corners (120 to 200 km/h)',
  fast: 'Fast corners (over 200 km/h)',
}

function defaultPair(session: CornerSession): [string, string] {
  const [pole] = session.drivers
  const mate = session.drivers.find((d) => d.team === pole.team && d.driver !== pole.driver)
  return [pole.driver, (mate ?? session.drivers[1]).driver]
}

export default function CornerComparison({ years }: { years: number[] }) {
  const [year, setYear] = useState(years[years.length - 1])
  const [data, setData] = useState<CornersFile | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [round, setRound] = useState('')
  const [pair, setPair] = useState<[string, string]>(['', ''])
  const [speedClass, setSpeedClass] = useState<SpeedClass>('slow')
  const [showTable, setShowTable] = useState(false)

  useEffect(() => {
    setData(null)
    setError(null)
    fetchAnalytics<CornersFile>(`corners-${year}.json`)
      .then((d) => {
        setData(d)
        const last = d.sessions[d.sessions.length - 1]
        if (last) {
          setRound(last.round)
          setPair(defaultPair(last))
        }
      })
      .catch((e: Error) => setError(e.message))
  }, [year])

  const session = data?.sessions.find((s) => s.round === round) ?? null

  const changeRound = (r: string) => {
    setRound(r)
    const s = data?.sessions.find((x) => x.round === r)
    if (s) setPair(defaultPair(s))
  }

  const rows = useMemo(() => {
    if (!session) return []
    const a = session.drivers.find((d) => d.driver === pair[0])
    const b = session.drivers.find((d) => d.driver === pair[1])
    if (!a || !b) return []
    return session.zones.map((z) => {
      const za = a.zones[String(z.zone)]
      const zb = b.zones[String(z.zone)]
      const minA = za?.[1] ?? null
      const minB = zb?.[1] ?? null
      const brkA = za?.[2] ?? null
      const brkB = zb?.[2] ?? null
      return {
        label: `T${z.zone}`,
        zone: z.zone,
        distance: z.distance,
        speedClass: z.speedClass,
        minA, minB, brkA, brkB,
        speedDelta: minA !== null && minB !== null ? minA - minB : null,
        brakeDelta: brkA !== null && brkB !== null ? brkA - brkB : null,
      }
    })
  }, [session, pair])

  const profile = useMemo(() => {
    if (!data) return []
    return data.profiles
      .filter((p) => p.speedClass === speedClass && p.zones >= 10 && p.minSpeedVsMate !== null)
      .sort((x, y) => (y.minSpeedVsMate ?? 0) - (x.minSpeedVsMate ?? 0))
  }, [data, speedClass])

  const driverOptions = session?.drivers.map((d) => ({
    value: d.driver,
    label: `${d.driver} (${d.team})`,
    media: <DriverAvatar code={d.driver} year={year} size={24} />,
  })) ?? []

  return (
    <Section
      id="corners"
      title="Corner speed and braking"
      aside={
        <>
          <Select label="Season" value={year} options={years.map((y) => ({ value: y, label: String(y) }))} onChange={setYear} />
          {data && (
            <Select
              label="Qualifying"
              value={round}
              options={data.sessions.map((s) => ({ value: s.round, label: `R${s.roundNumber} ${s.event.replace(' Grand Prix', '')}` }))}
              onChange={changeRound}
            />
          )}
        </>
      }
    >
      {!data || !session ? (
        <LoadState error={error} />
      ) : (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-3">
            <CustomSelect
              className="w-72 max-w-full"
              value={pair[0]}
              options={driverOptions}
              onChange={(v) => setPair([String(v), pair[1]])}
            />
            <span className="text-xs text-subtext">vs</span>
            <CustomSelect
              className="w-72 max-w-full"
              value={pair[1]}
              options={driverOptions}
              onChange={(v) => setPair([pair[0], String(v)])}
            />
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <DeltaChart
              title={`Minimum speed, ${pair[0]} minus ${pair[1]} (km/h)`}
              hint={`Bars above zero: ${pair[0]} carried more speed through the corner.`}
              rows={rows}
              dataKey="speedDelta"
              positiveIsGood
              unit="km/h"
              pair={pair}
              year={year}
            />
            <DeltaChart
              title={`Braking distance, ${pair[0]} minus ${pair[1]} (m)`}
              hint={`Bars below zero: ${pair[0]} braked over a shorter distance (later, harder).`}
              rows={rows}
              dataKey="brakeDelta"
              positiveIsGood={false}
              unit="m"
              pair={pair}
              year={year}
            />
          </div>

          <div className="mt-3 flex justify-end">
            <TableToggle open={showTable} onToggle={() => setShowTable(!showTable)} />
          </div>
          {showTable && (
            <div className="mt-2 overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="text-subtext">
                  <tr className="border-b border-border text-left">
                    <th className="py-1.5 pr-3">Zone</th>
                    <th className="pr-3">Lap position</th>
                    <th className="pr-3">Type</th>
                    <th className="pr-3 text-right">{pair[0]} min km/h</th>
                    <th className="pr-3 text-right">{pair[1]} min km/h</th>
                    <th className="pr-3 text-right">{pair[0]} braking m</th>
                    <th className="text-right">{pair[1]} braking m</th>
                  </tr>
                </thead>
                <tbody className="font-mono">
                  {rows.map((r) => (
                    <tr key={r.zone} className="border-b border-border/60">
                      <td className="py-1.5 pr-3">{r.label}</td>
                      <td className="pr-3">{Math.round(r.distance)} m</td>
                      <td className="pr-3">{r.speedClass}</td>
                      <td className="pr-3 text-right">{fmt(r.minA)}</td>
                      <td className="pr-3 text-right">{fmt(r.minB)}</td>
                      <td className="pr-3 text-right">{fmt(r.brkA, 0)}</td>
                      <td className="text-right">{fmt(r.brkB, 0)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div className="mt-10 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
            <div>
              <h3 className="block-title">Season profile: minimum speed vs teammate</h3>
              <p className="text-xs text-subtext">
                Average over every {year} qualifying lap, same car, so the gap is down to the driver.
              </p>
            </div>
            <Select
              label="Corners"
              value={speedClass}
              options={(['slow', 'medium', 'fast'] as SpeedClass[]).map((c) => ({ value: c, label: SPEED_CLASS_LABEL[c] }))}
              onChange={setSpeedClass}
            />
          </div>
          <div className="mt-3" style={{ height: Math.max(240, profile.length * 26 + 40) }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={profile} layout="vertical" margin={{ top: 4, right: 40, bottom: 4, left: 8 }} barCategoryGap={4}>
                <CartesianGrid stroke={GRID} horizontal={false} />
                <XAxis type="number" {...axisProps} unit=" km/h" />
                <YAxis type="category" dataKey="driver" {...axisProps} interval={0} width={64} tick={<DriverTick axis="y" year={year} fill={TEXT_SECONDARY} />} />
                <ReferenceLine x={0} stroke="#52525b" />
                <Tooltip
                  cursor={{ fill: 'rgba(255,255,255,0.04)' }}
                  content={({ active, payload }) => {
                    if (!active || !payload?.length) return null
                    const p = payload[0].payload as (typeof profile)[number]
                    return (
                      <TooltipBox
                        title={`${p.driver} (${p.team})`}
                        rows={[
                          { label: 'vs teammate', value: `${fmt(p.minSpeedVsMate, 2, true)} km/h` },
                          { label: 'standard error', value: `±${fmt(p.minSpeedVsMateSe, 2)}` },
                          { label: 'vs field median', value: `${fmt(p.minSpeedVsField, 2, true)} km/h` },
                          { label: 'braking vs teammate', value: `${fmt(p.brakingVsMate, 1, true)} m` },
                          { label: 'corners measured', value: String(p.zones) },
                        ]}
                      />
                    )
                  }}
                />
                <Bar dataKey="minSpeedVsMate" radius={[0, 4, 4, 0]} maxBarSize={14}>
                  {profile.map((p) => (
                    <Cell key={p.driver} fill={(p.minSpeedVsMate ?? 0) >= 0 ? DIVERGE_POS : DIVERGE_NEG} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
          <Note>
            How this is measured: each driver&apos;s fastest valid qualifying lap, corner by corner using the
            circuit&apos;s official turn numbers. Only corners where the field brakes are compared; braking
            distance runs from the braking point to the slowest point of the corner. Drivers with fewer than 10
            measured corners in a class are left out. Speeds come from car telemetry sampled a few times a
            second, so single-corner gaps under about 2 km/h are within noise; season averages are steadier.
          </Note>
        </>
      )}
    </Section>
  )
}

type DeltaRow = {
  label: string
  zone: number
  distance: number
  speedClass: string
  minA: number | null
  minB: number | null
  brkA: number | null
  brkB: number | null
  speedDelta: number | null
  brakeDelta: number | null
}

function DeltaChart({ title, hint, rows, dataKey, positiveIsGood, unit, pair, year }: {
  title: string
  hint: string
  rows: DeltaRow[]
  dataKey: 'speedDelta' | 'brakeDelta'
  positiveIsGood: boolean
  unit: string
  pair: [string, string]
  year: number
}) {
  return (
    <div>
      <h3 className="block-title">{title}</h3>
      <p className="mb-2 text-xs text-subtext">{hint}</p>
      <div className="flex gap-4 text-xs text-subtext mb-1">
        <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full" style={{ background: DIVERGE_POS }} /><DriverAvatar code={pair[0]} year={year} size={20} />{pair[0]} ahead</span>
        <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full" style={{ background: DIVERGE_NEG }} /><DriverAvatar code={pair[1]} year={year} size={20} />{pair[1]} ahead</span>
      </div>
      <div className="h-64">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={rows} margin={{ top: 8, right: 8, bottom: 0, left: -8 }} barCategoryGap="25%">
            <CartesianGrid stroke={GRID} vertical={false} />
            <XAxis dataKey="label" {...axisProps} />
            <YAxis {...axisProps} />
            <ReferenceLine y={0} stroke="#52525b" />
            <Tooltip
              cursor={{ fill: 'rgba(255,255,255,0.04)' }}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null
                const r = payload[0].payload as DeltaRow
                const isSpeed = dataKey === 'speedDelta'
                return (
                  <TooltipBox
                    title={`Turn ${r.zone} · ${Math.round(r.distance)} m · ${r.speedClass}`}
                    rows={[
                      { label: pair[0], value: `${fmt(isSpeed ? r.minA : r.brkA, isSpeed ? 1 : 0)} ${unit}`, color: SERIES_A },
                      { label: pair[1], value: `${fmt(isSpeed ? r.minB : r.brkB, isSpeed ? 1 : 0)} ${unit}`, color: SERIES_B },
                      { label: 'difference', value: `${fmt(r[dataKey], 1, true)} ${unit}` },
                    ]}
                  />
                )
              }}
            />
            <Bar dataKey={dataKey} radius={[4, 4, 4, 4]} maxBarSize={28}>
              {rows.map((r) => {
                const v = r[dataKey] ?? 0
                const aAhead = positiveIsGood ? v >= 0 : v <= 0
                return <Cell key={r.zone} fill={aAhead ? DIVERGE_POS : DIVERGE_NEG} />
              })}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}
