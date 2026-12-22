'use client'

import React, { useState } from 'react'
import { Trophy, Users, Building2, GitCompare, Map, Route } from 'lucide-react'
import SeasonOverview from './season/SeasonOverview'
import DriverStandingsTable from './season/DriverStandingsTable'
import TeamStandingsTable from './season/TeamStandingsTable'
import HeadToHeadComparison from './season/HeadToHeadComparison'
import TrackByTrackAnalysis from './season/TrackByTrackAnalysis'
import TrackTypeAnalysis from './season/TrackTypeAnalysis'
import LoadingIndicator from '../LoadingIndicator'
import CustomSelect from '../CustomSelect'
import SeasonControls from '../SeasonControls'
import { useSeasonData } from '../useSeasonData'
import SectionHeader from '../SectionHeader'

type SeasonTab = 'overview' | 'drivers' | 'teams' | 'head-to-head' | 'tracks' | 'track-types'

type SeasonReviewPanelProps = {
  year: number
  years: number[]
  onYearChange: (year: number) => void
  initialTab?: SeasonTab
  selectedDrivers?: string[]
  onDriversChange?: (drivers: string[]) => void
}

const seasonTabs: Array<{
  id: SeasonTab
  label: string
  icon: React.ComponentType<{ className?: string }>
}> = [
  { id: 'overview', label: 'Overview', icon: Trophy },
  { id: 'drivers', label: 'Drivers', icon: Users },
  { id: 'teams', label: 'Teams', icon: Building2 },
  { id: 'head-to-head', label: 'Head to head', icon: GitCompare },
  { id: 'tracks', label: 'Driver results', icon: Map },
  { id: 'track-types', label: 'Track types', icon: Route },
]

export default function SeasonReviewPanel({
  year,
  years,
  onYearChange,
  initialTab = 'overview',
  selectedDrivers = [],
  onDriversChange,
}: SeasonReviewPanelProps) {
  const [selectedTab, setSelectedTab] = useState<SeasonTab>(initialTab)
  const { seasonData, loading, error } = useSeasonData(year)

  const inProgress = seasonData != null && !seasonData.isSeasonComplete && seasonData.totalRaces > 0

  return (
    <div className="relative space-y-8">
      <div className="flex flex-col-reverse gap-3 border-b border-gray-700/60 md:flex-row md:items-end md:justify-between">
        <div className="flex min-w-0 overflow-x-auto scrollbar-hide">
          {seasonTabs.map((tab) => {
            const isSelected = selectedTab === tab.id
            return (
              <button
                key={tab.id}
                type="button"
                aria-pressed={isSelected}
                onClick={() => setSelectedTab(tab.id)}
                className={`group px-3 py-2 text-xs font-medium rounded-t-lg whitespace-nowrap flex items-center gap-1.5 flex-shrink-0 border-b-2 transition-all duration-200 ease-out ${
                  isSelected
                    ? 'bg-accent/15 text-accent border-accent'
                    : 'text-gray-400 hover:text-gray-200 hover:bg-gray-800/40 border-transparent'
                }`}
              >
                <tab.icon className="w-4 h-4 flex-shrink-0" />
                {tab.label}
              </button>
            )
          })}
        </div>
        <div className="flex shrink-0 items-center gap-3 md:pb-2">
          <span className="text-xs text-gray-400">Season</span>
          <CustomSelect
            options={years.map((y) => ({ label: String(y), value: y }))}
            value={year}
            onChange={(v) => onYearChange(Number(v))}
            placeholder="Year"
            placeholderValue={0}
            className="w-[108px]"
            minWidth="108px"
          />
        </div>
      </div>

      <div className="relative min-h-[420px]">
        {loading && (
          <LoadingIndicator label={`Loading ${year} season data...`} className="py-20" />
        )}

        {error && (
          <div className="rounded border border-red-500/40 bg-red-500/10 px-4 py-3 text-sm text-red-300">
            <div className="font-semibold mb-1">Error loading season data</div>
            <div className="text-red-400/80">{error}</div>
          </div>
        )}

        {!loading && !error && seasonData && (
          <div key={selectedTab} className="animate-in fade-in duration-200">
            {selectedTab === 'overview' && (
              <>
                {inProgress && (
                  <div className="mb-5 flex items-center gap-4">
                    <span className="shrink-0 text-sm text-gray-300">
                      {seasonData.completedRaces} of {seasonData.totalRaces} races completed
                    </span>
                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-gray-800">
                      <div
                        className="h-full rounded-full bg-gradient-to-r from-accent/80 to-accent"
                        style={{
                          width: `${Math.min(100, (seasonData.completedRaces / seasonData.totalRaces) * 100)}%`,
                        }}
                      />
                    </div>
                  </div>
                )}
                <SeasonOverview
                  seasonData={seasonData}
                  onOpenDrivers={() => setSelectedTab('drivers')}
                  onOpenTeams={() => setSelectedTab('teams')}
                />
              </>
            )}
            {selectedTab === 'drivers' && (
              <>
                <SectionHeader title="Driver standings" />
                <DriverStandingsTable seasonData={seasonData} />
              </>
            )}
            {selectedTab === 'teams' && (
              <>
                <SectionHeader title="Constructor standings" />
                <TeamStandingsTable seasonData={seasonData} />
              </>
            )}
            {selectedTab === 'head-to-head' && (
              <>
                <SectionHeader title="Head to head" />
                <HeadToHeadComparison seasonData={seasonData} selectedDrivers={selectedDrivers} />
              </>
            )}
            {selectedTab === 'tracks' && (
              <>
                <SectionHeader title="Driver results" />
                <TrackByTrackAnalysis
                  key={year}
                  seasonData={seasonData}
                  selectedDrivers={selectedDrivers}
                />
              </>
            )}
            {selectedTab === 'track-types' && (
              <div className="space-y-4">
                <SectionHeader title="Results by track type" />
                <SeasonControls
                  year={year}
                  selectedDrivers={selectedDrivers}
                  onDriversChange={onDriversChange ?? (() => {})}
                />
                <TrackTypeAnalysis seasonData={seasonData} selectedDrivers={selectedDrivers} />
              </div>
            )}
          </div>
        )}

        {!loading && !error && !seasonData && (
          <div className="text-center text-gray-400 py-20">No results for {year} yet</div>
        )}
      </div>

      <div className="absolute inset-0 !mt-0 bg-gradient-to-br from-accent/5 via-transparent to-transparent rounded-lg pointer-events-none -z-10" />
    </div>
  )
}
