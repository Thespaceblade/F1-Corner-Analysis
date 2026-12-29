/**
 * Every address the site answers to, with the title and description search
 * engines and shared links show for it. The page routes, the sitemap and the
 * "not found" check all read from here, so a new driver, team or race weekend
 * in the season files gets its page in all three.
 */

import type { Metadata } from 'next'
import { getAvailableCalendarYears, getCalendarForYear } from './calendarData'
import { getDriverName, getSeasonTeams, getSupportedSeasonYears } from './seasonMetadata'

// The site also answers at f1.jasonindata.com; this is the main address.
export const SITE_URL = 'https://telapex.jasonindata.com'
export const SITE_NAME = 'Telapex'

export type SitePage = {
  path: string
  title: string
  description: string
}

export const sectionPages = {
  circuits: {
    path: '/race',
    title: 'F1 circuits and race weekends',
    description:
      'Pick a Formula 1 race weekend and compare drivers by lap time, corner speed, sector, stint and tyre.',
  },
  season: {
    path: '/season',
    title: 'F1 season standings and results',
    description:
      'Formula 1 driver and constructor standings, points round by round, and head to head comparisons for each season.',
  },
  teams: {
    path: '/teams',
    title: 'F1 teams',
    description: 'Every Formula 1 team by season, with points, wins and results at each circuit.',
  },
  drivers: {
    path: '/drivers',
    title: 'F1 drivers',
    description: 'Every Formula 1 driver by season, with points, wins and results at each circuit.',
  },
  analysis: {
    path: '/analysis',
    title: 'Corner, tyre and qualifying analysis',
    description: 'Driver corner comparisons, tyre wear curves and a qualifying pace prediction model.',
  },
} satisfies Record<string, SitePage>

/** "2026", or "2024 to 2026". Years are in ascending order. */
function yearSpan(years: number[]): string {
  const first = years[0]
  const last = years[years.length - 1]
  return first === last ? String(first) : `${first} to ${last}`
}

/** Teams and drivers that have left the grid carry their years in the title. */
function resultsTitle(name: string, years: number[]): string {
  const current = years.includes(Math.max(...getSupportedSeasonYears()))
  return current ? `${name} F1 results` : `${name} F1 results, ${yearSpan(years)}`
}

function buildRacePages(): Map<string, SitePage> {
  const races = new Map<string, { name: string; location: string; years: number[] }>()
  for (const year of getAvailableCalendarYears()) {
    for (const round of getCalendarForYear(year)?.rounds ?? []) {
      const race = races.get(round.id) ?? { name: '', location: '', years: [] }
      race.name = round.name
      // The circuit the race calls home: the 2026 Bahrain Grand Prix ran in
      // Malaysia, but its page also holds the years at Sakhir.
      race.location ||= round.location
      if (round.status === 'completed') race.years.push(year)
      races.set(round.id, race)
    }
  }

  return new Map(
    [...races].map(([id, { name, location, years }]) => {
      const title = name.includes(location) ? name : `${name} (${location})`
      const span = years.length ? `, ${yearSpan(years)}` : ''
      return [
        id,
        {
          path: `/race/${id}`,
          title,
          description: `Lap times, corner speeds, sectors and tyre stints for every driver at the ${title}${span}.`,
        },
      ]
    }),
  )
}

function buildTeamPages(): Map<string, SitePage> {
  const teams = new Map<string, { name: string; years: number[] }>()
  for (const year of getSupportedSeasonYears()) {
    for (const { id, shortName } of getSeasonTeams(year)) {
      teams.set(id, { name: shortName, years: [...(teams.get(id)?.years ?? []), year] })
    }
  }

  return new Map(
    [...teams].map(([id, { name, years }]) => [
      id,
      {
        path: `/teams/${id}`,
        title: resultsTitle(name, years),
        description: `Points, wins, podiums and results at every circuit for ${name}, ${yearSpan(years)}.`,
      },
    ]),
  )
}

function buildDriverPages(): Map<string, SitePage> {
  const drivers = new Map<string, Set<number>>()
  for (const year of getSupportedSeasonYears()) {
    for (const team of getSeasonTeams(year)) {
      for (const { code } of team.drivers) {
        drivers.set(code, (drivers.get(code) ?? new Set()).add(year))
      }
    }
  }

  return new Map(
    [...drivers].map(([code, yearSet]) => {
      const name = getDriverName(code) ?? code
      const years = [...yearSet]
      return [
        code,
        {
          path: `/drivers/${code}`,
          title: resultsTitle(name, years),
          description: `Points, wins, podiums and results at every circuit for ${name}, ${yearSpan(years)}.`,
        },
      ]
    }),
  )
}

/** Keyed by calendar id, e.g. "italy". */
export const racePages = buildRacePages()
/** Keyed by team id, e.g. "red-bull". */
export const teamPages = buildTeamPages()
/** Keyed by upper-case driver code, e.g. "VER". */
export const driverPages = buildDriverPages()

/** Driver links work in either case (/drivers/ver). */
export function getDriverPage(driverCode: string): SitePage | undefined {
  return driverPages.get(driverCode.toUpperCase())
}

export function getAllPages(): SitePage[] {
  return [
    ...Object.values(sectionPages),
    ...racePages.values(),
    ...teamPages.values(),
    ...driverPages.values(),
  ]
}

const SHARE_IMAGE = { url: '/og.png', width: 1200, height: 630 }

/** Search and share-card metadata for one page. */
export function pageMetadata({ path, title, description }: SitePage): Metadata {
  const shareTitle = `${title} | ${SITE_NAME}`
  return {
    title,
    description,
    alternates: { canonical: path },
    // A page's openGraph replaces the layout's, so the shared fields repeat here.
    openGraph: {
      title: shareTitle,
      description,
      url: path,
      siteName: 'JasonInData',
      images: [SHARE_IMAGE],
      type: 'website',
    },
    twitter: { card: 'summary_large_image', title: shareTitle, description, images: [SHARE_IMAGE.url] },
  }
}
