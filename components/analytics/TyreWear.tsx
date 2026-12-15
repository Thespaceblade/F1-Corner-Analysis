'use client'

import React, { useEffect, useMemo, useState } from 'react'
import {
  Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import { TyresFile, fetchAnalytics } from '../../lib/analyticsTypes'
import {
  AXIS, COMPOUND_STYLE, DIVERGE_NEG, DIVERGE_POS, GRID, LoadState, Note, Section, Select, StatTile, TableToggle,
  TooltipBox, axisProps, fmt,
} from './shared'

const COMPOUNDS = ['SOFT', 'MEDIUM', 'HARD'] as const

export default function TyreWear({ years }: { years: number[] }) {
  const [data, setData] = useState<TyresFile | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [year, setYear] = useState(years[years.length - 1])
  const [showTable, setShowTable] = useState(false)

  useEffect(() => {
    fetchAnalytics<TyresFile>('tyres.json').then(setData).catch((e: Error) => setError(e.message))
  }, [])

  const curve = useMemo(() => {
    if (!data) return []
    const byAge = new Map<number, Record<string, number>>()
    for (const c of data.curves) {
      if (c.year !== year) continue
      const row = byAge.get(c.tyreLife) ?? { tyreLife: c.tyreLife }
      row[c.compound] = c.median
      row[`${c.compound}_n`] = c.n
      byAge.set(c.tyreLife, row)
    }
    return Array.from(byAge.values()).sort((a, b) => a.tyreLife - b.tyreLife)
  }, [data, year])

  const lastAge = useMemo(() => {
    const out: Record<string, number> = {}
    for (const row of curve) for (const c of COMPOUNDS) if (row[c] !== undefined) out[c] = row.tyreLife
    return out
  }, [curve])

  // End labels sit at each line's last point; when two end close together
  // (in value), push the lower one down so the names never overlap.
  const labelNudge = useMemo(() => {
    const ends = COMPOUNDS.map((c) => {
      const row = curve.find((r) => r.tyreLife === lastAge[c])
      return { c, v: row ? row[c] : undefined, age: lastAge[c] }
    }).filter((e): e is { c: (typeof COMPOUNDS)[number]; v: number; age: number } => e.v !== undefined)
    const out: Record<string, number> = {}
    const sorted = [...ends].sort((a, b) => b.v - a.v)
    const yMax = Math.max(...curve.flatMap((r) => COMPOUNDS.map((c) => r[c] ?? -Infinity)))
    const yMin = Math.min(...curve.flatMap((r) => COMPOUNDS.map((c) => r[c] ?? Infinity)))
    const pxPerUnit = 230 / Math.max(yMax - yMin, 0.1)
    let prevY = -Infinity
    for (const e of sorted) {
      const y = (yMax - e.v) * pxPerUnit
      const placed = Math.max(y, prevY + 14)
      out[e.c] = placed - y
      prevY = placed
    }
    return out
  }, [curve, lastAge])

  const teams = useMemo(
    () => (data?.teams ?? []).filter((t) => t.year === year).sort((a, b) => a.relSlope - b.relSlope),
    [data, year],
  )
  const compoundRates = (data?.byCompound ?? []).filter((c) => c.year === year)

  return (
    <Section
      id="tyres"
      kicker="Race pace"
      title="Tyre wear curves"
      aside={<Select label="Season" value={year} options={years.map((y) => ({ value: y, label: String(y) }))} onChange={setYear} />}
    >
      {!data ? (
        <LoadState error={error} />
      ) : (
        <>
          <div className="grid grid-cols-3 gap-3">
            {COMPOUNDS.map((c) => {
              const r = compoundRates.find((x) => x.compound === c)
              return (
                <StatTile
                  key={c}
                  label={`${COMPOUND_STYLE[c].label} degradation`}
                  value={r ? `${fmt(r.slope * 1000, 0)} ms/lap` : 'n/a'}
                  sub={r ? `median of ${r.stints} stints` : undefined}
                />
              )
            })}
          </div>

          <div className="mt-6 grid gap-8 lg:grid-cols-5">
            <div className="lg:col-span-3">
              <h3 className="text-sm font-semibold">Time lost to tyre wear (s), by tyre age</h3>
              <p className="mb-2 text-xs text-subtext">Fuel corrected, relative to the first laps of each stint. Median of all stints.</p>
              <div className="mb-1 flex gap-4 text-xs text-subtext">
                {COMPOUNDS.map((c) => (
                  <span key={c} className="flex items-center gap-1.5">
                    <svg width="18" height="6"><line x1="0" y1="3" x2="18" y2="3" stroke={COMPOUND_STYLE[c].color} strokeWidth="2" strokeDasharray={COMPOUND_STYLE[c].dash} /></svg>
                    {COMPOUND_STYLE[c].label}
                  </span>
                ))}
              </div>
              <div className="h-72">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={curve} margin={{ top: 8, right: 56, bottom: 16, left: -8 }}>
                    <CartesianGrid stroke={GRID} vertical={false} />
                    <XAxis dataKey="tyreLife" type="number" domain={['dataMin', 'dataMax']} {...axisProps}
                      label={{ value: 'Tyre age (laps)', position: 'insideBottom', offset: -8, fill: AXIS, fontSize: 11 }} />
                    <YAxis {...axisProps} />
                    <ReferenceLine y={0} stroke="#52525b" />
                    <Tooltip
                      cursor={{ stroke: '#52525b' }}
                      content={({ active, payload, label }) => {
                        if (!active || !payload?.length) return null
                        return (
                          <TooltipBox
                            title={`Lap ${label} of stint`}
                            rows={payload.map((p) => ({
                              label: COMPOUND_STYLE[String(p.dataKey)].label,
                              value: `${fmt(p.value as number, 2, true)} s`,
                              color: COMPOUND_STYLE[String(p.dataKey)].color,
                            }))}
                          />
                        )
                      }}
                    />
                    {COMPOUNDS.map((c) => (
                      <Line
                        key={c}
                        dataKey={c}
                        stroke={COMPOUND_STYLE[c].color}
                        strokeWidth={2}
                        strokeDasharray={COMPOUND_STYLE[c].dash}
                        dot={false}
                        connectNulls
                        isAnimationActive={false}
                        label={(props: { x: number; y: number; index: number }) =>
                          curve[props.index]?.tyreLife === lastAge[c] ? (
                            <text key={c} x={props.x + 6} y={props.y + 4 + (labelNudge[c] ?? 0)} fill="#d4d4d8" fontSize={11}>{COMPOUND_STYLE[c].label}</text>
                          ) : <g key={`${c}-${props.index}`} />
                        }
                      />
                    ))}
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="lg:col-span-2">
              <h3 className="text-sm font-semibold">Team tyre wear vs the field (ms/lap)</h3>
              <p className="mb-2 text-xs text-subtext">Compared within the same race and compound, so track and weather cancel out. Left is gentler on tyres.</p>
              <div style={{ height: Math.max(260, teams.length * 24 + 30) }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={teams.map((t) => ({ ...t, relMs: t.relSlope * 1000 }))} layout="vertical" margin={{ top: 4, right: 16, bottom: 4, left: 8 }}>
                    <CartesianGrid stroke={GRID} horizontal={false} />
                    <XAxis type="number" {...axisProps} />
                    <YAxis type="category" dataKey="team" {...axisProps} width={130} />
                    <ReferenceLine x={0} stroke="#52525b" />
                    <Tooltip
                      cursor={{ fill: 'rgba(255,255,255,0.04)' }}
                      content={({ active, payload }) => {
                        if (!active || !payload?.length) return null
                        const t = payload[0].payload as (typeof teams)[number] & { relMs: number }
                        return (
                          <TooltipBox title={t.team} rows={[
                            { label: 'vs field', value: `${fmt(t.relMs, 1, true)} ms/lap` },
                            { label: 'median rate', value: `${fmt(t.slope * 1000, 0)} ms/lap` },
                            { label: 'stints', value: String(t.stints) },
                          ]} />
                        )
                      }}
                    />
                    <Bar dataKey="relMs" maxBarSize={14} radius={[4, 4, 4, 4]}>
                      {teams.map((t) => <Cell key={t.team} fill={t.relSlope <= 0 ? DIVERGE_POS : DIVERGE_NEG} />)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          <div className="mt-3 flex justify-end">
            <TableToggle open={showTable} onToggle={() => setShowTable(!showTable)} />
          </div>
          {showTable && (
            <div className="mt-2 max-h-72 overflow-auto">
              <table className="w-full text-xs">
                <thead className="text-subtext sticky top-0 bg-panel">
                  <tr className="border-b border-border text-left">
                    <th className="py-1.5 pr-3">Tyre age</th>
                    {COMPOUNDS.map((c) => <th key={c} className="pr-3 text-right">{COMPOUND_STYLE[c].label} (s)</th>)}
                  </tr>
                </thead>
                <tbody className="font-mono">
                  {curve.map((r) => (
                    <tr key={r.tyreLife} className="border-b border-border/60">
                      <td className="py-1 pr-3">{r.tyreLife}</td>
                      {COMPOUNDS.map((c) => <td key={c} className="pr-3 text-right">{fmt(r[c], 2, true)}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <Note>
            Method: green-flag race laps only, without pit laps, safety car laps or laps far off the
            driver&apos;s stint pace. Each lap is corrected for fuel burn at {fmt(data.fuelEffectSPerLap * 1000, 0)} ms
            per lap of fuel, then a straight line is fitted to lap time against tyre age for every stint of
            at least 6 laps. The slope of that line is the degradation rate. Early stint laps can read
            slightly negative while tyres come up to temperature. The curve pools stints from every track,
            so its later laps lean toward low-wear circuits where long stints are possible; the per-stint
            rates in the tiles above are the steadier measure.
          </Note>
        </>
      )}
    </Section>
  )
}
