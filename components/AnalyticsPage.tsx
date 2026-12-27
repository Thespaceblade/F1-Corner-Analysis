'use client'

import React from 'react'
import AppShell from './AppShell'
import CornerComparison from './analytics/CornerComparison'
import TyreWear from './analytics/TyreWear'
import PaceModel from './analytics/PaceModel'
import LivePredictions from './analytics/LivePredictions'

const YEARS = [2024, 2025, 2026]

export default function AnalyticsPage() {
  return (
    <AppShell
      kicker="Data science"
      title="Analysis"
      description="How drivers differ through the corners, how fast each compound wears, and a model that predicts qualifying pace, scored against every result."
    >
      <nav className="mb-6 flex flex-wrap gap-2 text-xs">
        {[
          ['#live', 'Live qualifying predictions'],
          ['#corners', 'Corner speed and braking'],
          ['#tyres', 'Tyre wear curves'],
          ['#pace', 'Qualifying pace model'],
        ].map(([href, label]) => (
          <a key={href} href={href} className="rounded-full border border-border px-3 py-1 text-subtext hover:border-accent hover:text-text">
            {label}
          </a>
        ))}
      </nav>
      <div className="flex flex-col gap-14">
        <LivePredictions />
        <CornerComparison years={YEARS} />
        <TyreWear years={YEARS} />
        <PaceModel />
      </div>
    </AppShell>
  )
}
