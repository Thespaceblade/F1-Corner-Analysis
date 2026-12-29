import Link from 'next/link'
import AppShell from '../components/AppShell'
import { sectionPages } from '../lib/sitePages'

export const metadata = {
  title: 'Page not found',
  // The layout's canonical would name the bad address as a real page.
  alternates: { canonical: null },
}

const links = [
  { href: sectionPages.circuits.path, label: 'Circuits' },
  { href: sectionPages.season.path, label: 'Season' },
  { href: sectionPages.teams.path, label: 'Teams' },
  { href: sectionPages.drivers.path, label: 'Drivers' },
  { href: sectionPages.analysis.path, label: 'Analysis' },
]

export default function NotFound() {
  return (
    <AppShell headerVariant="hero" kicker="404" title="Page not found">
      <div className="panel p-8 text-center">
        <p className="text-sm text-gray-300">
          There is no page at this address. Check the link for a typo, or pick a section below.
        </p>
        <ul className="mt-5 flex flex-wrap justify-center gap-x-6 gap-y-3">
          {links.map(({ href, label }) => (
            <li key={href}>
              <Link href={href} className="text-sm text-accent no-underline hover:underline">
                {label}
              </Link>
            </li>
          ))}
        </ul>
      </div>
    </AppShell>
  )
}
