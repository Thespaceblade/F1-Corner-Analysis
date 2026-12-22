'use client'

import React, { useEffect, useMemo, useState } from 'react'
import {
  Bar, BarChart, CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart,
  Tooltip, XAxis, YAxis, ZAxis,
} from 'recharts'
import { PaceModelFile, fetchAnalytics } from '../../lib/analyticsTypes'
import { AXIS, GRID, LoadState, Note, SERIES_A, SERIES_B, Section, Select, StatTile, TableToggle, TooltipBox, axisProps, fmt } from './shared'
import DriverBadge from '../formatting/DriverBadge'

const METHOD_LABEL: Record<string, string> = {
  model: 'Model',
  teamForm: 'Baseline: team form',
  lastEvent: 'Baseline: last event',
}

export default function PaceModel() {
  const [data, setData] = useState<PaceModelFile | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [eventKey, setEventKey] = useState('')
  const [showTable, setShowTable] = useState(false)

  useEffect(() => {
    fetchAnalytics<PaceModelFile>('pace-model.json')
      .then((d) => {
        setData(d)
        const last = d.perEvent[d.perEvent.length - 1]
        if (last) setEventKey(`${last.year}-${last.roundNumber}`)
      })
      .catch((e: Error) => setError(e.message))
  }, [])

  const eventRows = useMemo(() => {
    if (!data) return []
    const rows = data.predictions.filter((p) => `${p.year}-${p.roundNumber}` === eventKey)
    const predOrder = [...rows].sort((a, b) => a.predModel - b.predModel || a.driver.localeCompare(b.driver))
    const actualOrder = [...rows].sort((a, b) => a.gapPct - b.gapPct)
    return actualOrder.map((r) => ({
      ...r,
      actualPos: actualOrder.indexOf(r) + 1,
      predPos: predOrder.indexOf(r) + 1,
    }))
  }, [data, eventKey])

  const series = useMemo(
    () => (data?.perEvent ?? []).map((e) => ({ ...e, label: `${String(e.year).slice(2)} R${e.roundNumber}` })),
    [data],
  )

  if (!data) {
    return (
      <Section id="pace" title="Qualifying pace model">
        <LoadState error={error} />
      </Section>
    )
  }

  const m = data.metrics
  const gain = 1 - m.model.maePct / m.teamForm.maePct
  const selected = data.perEvent.find((e) => `${e.year}-${e.roundNumber}` === eventKey)
  const maxGap = Math.max(1, ...eventRows.map((r) => Math.max(r.gapPct, r.predModel)))

  return (
    <Section id="pace" title="Qualifying pace model">
      <p className="max-w-3xl text-sm text-subtext">
        Predicts each driver&apos;s qualifying gap to pole before the session, from that
        weekend&apos;s practice, recent driver and team form, last year&apos;s result at the same track and, on
        sprint weekends, sprint qualifying. Every
        weekend from 2025 on is predicted by a model trained only on the weekends before it, so these
        numbers are what it would have scored live.
      </p>

      <div className="mt-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatTile emphasis label="Average error" value={`${fmt(m.model.maePct, 2)}%`} sub={`about ${fmt(m.model.maeSeconds, 2)} s a lap`} />
        <StatTile label="Better than team form" value={`${fmt(gain * 100, 0)}%`} sub={`baseline error ${fmt(m.teamForm.maePct, 2)}%`} />
        <StatTile label="Rank correlation" value={fmt(m.model.spearman, 2)} sub="Spearman, predicted vs actual order" />
        <StatTile label="Top 10 picked" value={`${fmt(m.model.top10Overlap * 10, 1)} / 10`} sub={`${m.testEvents} weekends, ${m.testRows} laps`} />
      </div>

      <div className="mt-4 overflow-x-auto">
        <table className="w-full text-xs">
          <thead className="text-subtext">
            <tr className="border-b border-border text-left">
              <th className="py-1.5 pr-3">Method</th>
              <th className="pr-3 text-right">Mean abs. error</th>
              <th className="pr-3 text-right">RMSE</th>
              <th className="pr-3 text-right">Rank corr.</th>
              <th className="pr-3 text-right">Pole correct</th>
              <th className="text-right">Top 10 overlap</th>
            </tr>
          </thead>
          <tbody className="font-mono">
            {(['model', 'teamForm', 'lastEvent'] as const).map((k) => (
              <tr key={k} className={`border-b border-border/60 ${k === 'model' ? 'text-text' : 'text-subtext'}`}>
                <td className="py-1.5 pr-3 font-sans">{METHOD_LABEL[k]}</td>
                <td className="pr-3 text-right">{fmt(m[k].maePct, 3)}%</td>
                <td className="pr-3 text-right">{fmt(m[k].rmsePct, 3)}%</td>
                <td className="pr-3 text-right">{fmt(m[k].spearman, 3)}</td>
                <td className="pr-3 text-right">{fmt(m[k].poleHitRate * 100, 0)}%</td>
                <td className="text-right">{fmt(m[k].top10Overlap * 10, 1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="mt-8">
        <h3 className="block-title">Average error per weekend (% of pole time)</h3>
        <div className="mb-1 mt-1 flex gap-4 text-xs text-subtext">
          <span className="flex items-center gap-1.5"><span className="h-0.5 w-4" style={{ background: SERIES_A }} />Model</span>
          <span className="flex items-center gap-1.5"><span className="h-0.5 w-4" style={{ background: SERIES_B }} />Team form baseline</span>
        </div>
        <div className="h-60">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={series} margin={{ top: 8, right: 8, bottom: 0, left: -8 }}>
              <CartesianGrid stroke={GRID} vertical={false} />
              <XAxis dataKey="label" {...axisProps} interval="preserveStartEnd" minTickGap={24} />
              <YAxis {...axisProps} />
              <Tooltip
                cursor={{ stroke: '#52525b' }}
                content={({ active, payload }) => {
                  if (!active || !payload?.length) return null
                  const e = payload[0].payload as (typeof series)[number]
                  return (
                    <TooltipBox title={`${e.year} ${e.event}`} rows={[
                      { label: 'Model', value: `${fmt(e.modelMae, 2)}%`, color: SERIES_A },
                      { label: 'Team form', value: `${fmt(e.teamFormMae, 2)}%`, color: SERIES_B },
                      { label: 'Rank corr.', value: fmt(e.modelSpearman, 2) },
                    ]} />
                  )
                }}
              />
              <Line dataKey="teamFormMae" stroke={SERIES_B} strokeWidth={2} dot={false} isAnimationActive={false} />
              <Line dataKey="modelMae" stroke={SERIES_A} strokeWidth={2} dot={false} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="mt-10 grid gap-8 lg:grid-cols-5">
        <div className="lg:col-span-3">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
            <div>
              <h3 className="block-title">Predicted vs actual gap to pole (%)</h3>
              <p className="text-xs text-subtext">
                {selected ? `Rank correlation ${fmt(selected.modelSpearman, 2)}, average error ${fmt(selected.modelMae, 2)}%.` : ''} Dots on the line were predicted exactly.
              </p>
            </div>
            <Select
              label="Weekend"
              value={eventKey}
              options={[...data.perEvent].reverse().map((e) => ({ value: `${e.year}-${e.roundNumber}`, label: `${e.year} R${e.roundNumber} ${e.event.replace(' Grand Prix', '')}` }))}
              onChange={setEventKey}
            />
          </div>
          <div className="mt-2 h-72">
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 8, right: 16, bottom: 16, left: -8 }}>
                <CartesianGrid stroke={GRID} />
                <XAxis type="number" dataKey="predModel" domain={[0, Math.ceil(maxGap)]} {...axisProps}
                  label={{ value: 'Predicted', position: 'insideBottom', offset: -8, fill: AXIS, fontSize: 11 }} />
                <YAxis type="number" dataKey="gapPct" domain={[0, Math.ceil(maxGap)]} {...axisProps}
                  label={{ value: 'Actual', angle: -90, position: 'insideLeft', offset: 18, fill: AXIS, fontSize: 11 }} />
                <ZAxis range={[70, 70]} />
                <ReferenceLine segment={[{ x: 0, y: 0 }, { x: Math.ceil(maxGap), y: Math.ceil(maxGap) }]} stroke="#52525b" strokeDasharray="4 4" />
                <Tooltip
                  cursor={false}
                  content={({ active, payload }) => {
                    if (!active || !payload?.length) return null
                    const r = payload[0].payload as (typeof eventRows)[number]
                    return (
                      <TooltipBox title={`${r.driver} (${r.team})`} rows={[
                        { label: 'predicted', value: `${fmt(r.predModel, 2)}% · P${r.predPos}` },
                        { label: 'actual', value: `${fmt(r.gapPct, 2)}% · P${r.actualPos}` },
                      ]} />
                    )
                  }}
                />
                <Scatter data={eventRows} fill={SERIES_A} stroke="#111111" strokeWidth={2} isAnimationActive={false} />
              </ScatterChart>
            </ResponsiveContainer>
          </div>
          <div className="flex justify-end">
            <TableToggle open={showTable} onToggle={() => setShowTable(!showTable)} />
          </div>
          {showTable && (
            <table className="mt-2 w-full text-xs">
              <thead className="text-subtext">
                <tr className="border-b border-border text-left">
                  <th className="py-1.5 pr-3">Actual</th>
                  <th className="pr-3">Driver</th>
                  <th className="pr-3 text-right">Predicted pos.</th>
                  <th className="pr-3 text-right">Predicted gap</th>
                  <th className="text-right">Actual gap</th>
                </tr>
              </thead>
              <tbody className="font-mono">
                {eventRows.map((r) => (
                  <tr key={r.driver} className="border-b border-border/60">
                    <td className="py-1 pr-3">P{r.actualPos}</td>
                    <td className="py-1 pr-3">
                      <DriverBadge code={r.driver} year={selected?.year} size="sm" />
                    </td>
                    <td className="pr-3 text-right">P{r.predPos}</td>
                    <td className="pr-3 text-right">{fmt(r.predModel, 2)}%</td>
                    <td className="text-right">{fmt(r.gapPct, 2)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        <div className="lg:col-span-2">
          <h3 className="block-title">What drives the prediction</h3>
          <p className="mb-2 text-xs text-subtext">Permutation importance: how much the error grows (percentage points) when a feature is shuffled. Top 12 features, measured on the latest season.</p>
          <div className="h-80">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.importance.slice(0, 12)} layout="vertical" margin={{ top: 4, right: 16, bottom: 4, left: 8 }}>
                <CartesianGrid stroke={GRID} horizontal={false} />
                <XAxis type="number" {...axisProps} />
                <YAxis type="category" dataKey="label" {...axisProps} width={200} />
                <Tooltip
                  cursor={{ fill: 'rgba(255,255,255,0.04)' }}
                  content={({ active, payload }) => {
                    if (!active || !payload?.length) return null
                    const f = payload[0].payload as PaceModelFile['importance'][number]
                    return <TooltipBox title={f.label} rows={[{ label: 'error increase', value: `${fmt(f.importance, 3)} ± ${fmt(f.std, 3)}` }]} />
                  }}
                />
                <Bar dataKey="importance" fill={SERIES_A} maxBarSize={14} radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <Note>
        {data.model}. Target: {data.target.toLowerCase()}. {data.validation}. Baselines: team form is
        {' '}{data.baselines.teamForm.toLowerCase()}; last event is {data.baselines.lastEvent.toLowerCase()}.
        Drivers more than 7% off pole (no representative lap) are left out. Seconds are approximate,
        converted at each track&apos;s pole time.
      </Note>
    </Section>
  )
}
