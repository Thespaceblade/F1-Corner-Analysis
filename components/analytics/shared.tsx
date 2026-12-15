'use client'

import React from 'react'

// Chart colours. Two-series comparisons use the validated categorical slots 1 and 2
// (dark-mode steps); diverging bars use blue for "better" and red for "worse".
export const SERIES_A = '#338ced'
export const SERIES_B = '#e76624'
export const DIVERGE_POS = '#338ced'
export const DIVERGE_NEG = '#eb6263'
export const GRID = '#27272a'
export const AXIS = '#71717a'
export const TEXT_SECONDARY = '#a1a1aa'

// Tyre compounds keep the colours used everywhere else on the site; lines also get
// a dash pattern and an end label so compound is never told by colour alone.
export const COMPOUND_STYLE: Record<string, { color: string; dash?: string; label: string }> = {
  SOFT: { color: '#dc2626', label: 'Soft' },
  MEDIUM: { color: '#eab308', dash: '6 4', label: 'Medium' },
  HARD: { color: '#d1d5db', dash: '2 4', label: 'Hard' },
}

export const axisProps = {
  stroke: AXIS,
  tick: { fill: TEXT_SECONDARY, fontSize: 11 },
  tickLine: false,
  axisLine: { stroke: GRID },
}

export function Section({ id, kicker, title, children, aside }: {
  id: string
  kicker: string
  title: string
  children: React.ReactNode
  aside?: React.ReactNode
}) {
  return (
    <section id={id} className="panel p-5 sm:p-6 scroll-mt-24">
      <header className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-[10px] uppercase tracking-[0.18em] text-accent font-semibold">{kicker}</p>
          <h2 className="font-display text-2xl sm:text-3xl uppercase tracking-wide">{title}</h2>
        </div>
        {aside && <div className="flex flex-wrap items-center gap-2">{aside}</div>}
      </header>
      {children}
    </section>
  )
}

export function Select<T extends string | number>({ label, value, options, onChange }: {
  label: string
  value: T
  options: Array<{ value: T; label: string }>
  onChange: (v: T) => void
}) {
  return (
    <label className="flex items-center gap-2 text-xs text-subtext">
      <span className="uppercase tracking-wider">{label}</span>
      <select
        className="rounded-input border border-border bg-surface px-2 py-1.5 text-sm text-text focus:outline-none focus:border-accent"
        value={String(value)}
        onChange={(e) => {
          const raw = e.target.value
          const match = options.find((o) => String(o.value) === raw)
          if (match) onChange(match.value)
        }}
      >
        {options.map((o) => (
          <option key={String(o.value)} value={String(o.value)}>
            {o.label}
          </option>
        ))}
      </select>
    </label>
  )
}

export function StatTile({ label, value, sub, emphasis }: { label: string; value: string; sub?: string; emphasis?: boolean }) {
  return (
    <div className={`rounded-card border p-4 ${emphasis ? 'border-accent/40 bg-accent/5' : 'border-border bg-surface/60'}`}>
      <p className="text-[10px] uppercase tracking-[0.16em] text-subtext">{label}</p>
      <p className="mt-1 font-display text-3xl tracking-wide">{value}</p>
      {sub && <p className="mt-1 text-xs text-subtext">{sub}</p>}
    </div>
  )
}

export function TooltipBox({ title, rows }: { title: string; rows: Array<{ label: string; value: string; color?: string }> }) {
  return (
    <div className="panel px-3 py-2 text-xs min-w-[150px]">
      <div className="mb-1 font-semibold text-gray-200">{title}</div>
      {rows.map((r) => (
        <div key={r.label} className="flex items-center justify-between gap-4">
          <span className="flex items-center gap-1.5 text-subtext">
            {r.color && <span className="inline-block h-2 w-2 rounded-full" style={{ background: r.color }} />}
            {r.label}
          </span>
          <span className="font-mono text-gray-100">{r.value}</span>
        </div>
      ))}
    </div>
  )
}

export function Note({ children }: { children: React.ReactNode }) {
  return <p className="mt-3 text-xs leading-relaxed text-subtext">{children}</p>
}

export function fmt(v: number | null | undefined, digits = 1, signed = false): string {
  if (v === null || v === undefined || Number.isNaN(v)) return 'n/a'
  const s = v.toFixed(digits)
  return signed && v > 0 ? `+${s}` : s
}

export function LoadState({ error }: { error?: string | null }) {
  return <p className="py-10 text-center text-sm text-subtext">{error ? `Could not load data: ${error}` : 'Loading...'}</p>
}

export function TableToggle({ open, onToggle }: { open: boolean; onToggle: () => void }) {
  return (
    <button type="button" onClick={onToggle} className="text-xs text-subtext underline underline-offset-2 hover:text-text">
      {open ? 'Hide table' : 'Show as table'}
    </button>
  )
}
