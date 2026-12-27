'use client'

import React, { useEffect, useState } from 'react'
import { LivePredictions as LiveFile, LiveRound, LiveWeekend, fetchLivePredictions } from '../../lib/analyticsTypes'
import { LoadState, Note, Section, Select, StatTile, fmt } from './shared'
import DriverBadge from '../formatting/DriverBadge'

const SESSION_NAME: Record<string, string> = {
  FP1: 'first practice', FP2: 'second practice', FP3: 'final practice', SQ: 'sprint qualifying',
}

const roundKey = (r: { year: number; round: string }) => `${r.year}/${r.round}`

/** In the visitor's own time zone. */
function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short',
  })
}

function listOf(codes: string[]): string {
  const names = codes.map((c) => SESSION_NAME[c] ?? c)
  return names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}` : names[0]
}

function NextUp({ weekend }: { weekend: LiveWeekend }) {
  const sprint = 'SQ' in weekend.sessions
  return (
    <div className="rounded-card border border-border bg-surface/60 p-4">
      <h3 className="block-title">Next: {weekend.event}</h3>
      <p className="mt-1 text-sm text-text">Qualifying starts {when(weekend.sessions.Q.start)}.</p>
      <p className="mt-1 text-xs text-subtext">
        {sprint
          ? 'The prediction appears after sprint qualifying.'
          : 'A first prediction appears after second practice, and an updated one after final practice.'}
      </p>
    </div>
  )
}

function RoundTable({ round }: { round: LiveRound }) {
  const actual = new Map((round.score?.actual ?? []).map((a) => [a.driver, a]))
  return (
    <div className="mt-3 overflow-x-auto">
      <table className="w-full text-xs">
        <thead className="text-subtext">
          <tr className="border-b border-border text-left">
            <th className="py-1.5 pr-2 sm:pr-3">Predicted</th>
            <th className="pr-2 sm:pr-3">Driver</th>
            <th className="hidden pr-3 sm:table-cell">Team</th>
            <th className="pr-2 text-right sm:pr-3">Predicted gap</th>
            {round.score && <th className="pr-2 text-right sm:pr-3">Actual gap</th>}
            {round.score && <th className="text-right">Actual</th>}
          </tr>
        </thead>
        <tbody className="font-mono">
          {round.predictions.map((p) => {
            const a = actual.get(p.driver)
            return (
              <tr key={p.driver} className="border-b border-border/60">
                <td className="py-1 pr-2 sm:pr-3">P{p.position}</td>
                <td className="py-1 pr-2 sm:pr-3"><DriverBadge code={p.driver} year={round.year} size="sm" /></td>
                <td className="hidden pr-3 font-sans text-subtext sm:table-cell">{p.team}</td>
                <td className="pr-2 text-right sm:pr-3">{fmt(p.gapPct, 2)}%</td>
                {round.score && <td className="pr-2 text-right sm:pr-3">{a ? `${fmt(a.gapPct, 2)}%` : 'no time'}</td>}
                {round.score && <td className="text-right">{a?.position ? `P${a.position}` : '-'}</td>}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export default function LivePredictions() {
  const [data, setData] = useState<LiveFile | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState('')
  const [now, setNow] = useState(0)

  useEffect(() => {
    fetchLivePredictions()
      .then((d) => {
        setData(d)
        setNow(Date.now())
        const last = d.rounds[d.rounds.length - 1]
        if (last) setSelected(roundKey(last))
      })
      .catch((e: Error) => setError(e.message))
  }, [])

  if (!data) {
    return (
      <Section id="live" title="Live qualifying predictions">
        <LoadState error={error} />
      </Section>
    )
  }

  const round = data.rounds.find((r) => roundKey(r) === selected)
  const published = new Set(data.rounds.map(roundKey))
  const next = data.schedule.find((w) => Date.parse(w.sessions.Q.start) > now && !published.has(roundKey(w)))
  const season = round && data.seasons[String(round.year)]

  return (
    <Section id="live" title="Live qualifying predictions">
      <p className="max-w-3xl text-sm text-subtext">
        The pace model&apos;s call for each qualifying, published before the session starts and scored
        once it is over. A stored prediction is never replaced. The last one stored
        before the session starts is the one that counts.
      </p>

      {season && (
        <div className="mt-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
          <StatTile emphasis label={`Average error, ${round.year}`} value={`${fmt(season.model.maePct, 2)}%`} sub={`team form baseline ${fmt(season.teamForm.maePct, 2)}%`} />
          <StatTile label="Pole called" value={`${season.model.poleHits} of ${season.events}`} sub={`team form baseline ${season.teamForm.poleHits}`} />
          <StatTile label="Top 10 picked" value={`${fmt(season.model.top10, 1)} / 10`} sub={`team form baseline ${fmt(season.teamForm.top10, 1)}`} />
          <StatTile label="Rank correlation" value={fmt(season.model.spearman, 2)} sub="Spearman, predicted vs actual order" />
        </div>
      )}

      {round && (
        <div className="mt-8">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
            <h3 className="block-title">{round.year} {round.event}</h3>
            <Select
              label="Weekend"
              value={selected}
              options={[...data.rounds].reverse().map((r) => ({ value: roundKey(r), label: `${r.year} R${r.roundNumber} ${r.event.replace(' Grand Prix', '')}` }))}
              onChange={setSelected}
            />
          </div>
          <p className="mt-1 text-xs text-subtext">
            Published {when(round.storedAt)}, using {listOf(round.inputs)}. Qualifying start: {when(round.qualifyingStart)}.
            {round.runUrl && (
              <>
                {' '}
                <a href={round.runUrl} target="_blank" rel="noreferrer" className="underline underline-offset-2 hover:text-text">See the run that made it</a>.
              </>
            )}
          </p>
          <p className="mt-2 text-sm text-text">
            {round.score
              ? `Average error ${fmt(round.score.model.maePct, 2)}% (team form ${fmt(round.score.teamForm.maePct, 2)}%). Predicted pole ${round.predictions[0].driver}, actual pole ${round.score.pole}. ${round.score.model.top10} of the top 10 picked.`
              : now < Date.parse(round.qualifyingStart)
                ? 'Not scored yet. Qualifying has not started.'
                : 'Not scored yet. The score follows once the results are in.'}
          </p>
          <RoundTable round={round} />
        </div>
      )}

      {next ? (
        <div className="mt-6"><NextUp weekend={next} /></div>
      ) : (
        !round && <p className="mt-5 text-sm text-text">Nothing is published yet. The first prediction comes with the next race weekend.</p>
      )}

      <Note>
        Gaps are a percentage of the pole time. Drivers without a time, or more than 7% off pole, are left out of the error.
      </Note>
    </Section>
  )
}
