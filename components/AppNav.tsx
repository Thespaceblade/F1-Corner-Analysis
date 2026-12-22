'use client'

import { useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import Image from 'next/image'
import { usePathname } from 'next/navigation'
import { Menu, X } from 'lucide-react'

type AppNavProps = {
  /** Optional context shown after the brand (e.g. current circuit name) */
  contextLabel?: string
  /**
   * overlay — absolute topbar for the homepage hero
   * page — document-flow topbar for tool pages
   */
  variant?: 'overlay' | 'page'
}

const links: Array<{
  href: string
  label: string
  match: (path: string) => boolean
  external?: boolean
}> = [
  {
    href: '/race',
    label: 'Circuits',
    match: (path) => path === '/race' || path.startsWith('/race/'),
  },
  {
    href: '/season',
    label: 'Season',
    match: (path) => path === '/season' || path.startsWith('/season/'),
  },
  {
    href: '/teams',
    label: 'Teams',
    match: (path) => path === '/teams' || path.startsWith('/teams/'),
  },
  {
    href: '/drivers',
    label: 'Drivers',
    match: (path) => path === '/drivers' || path.startsWith('/drivers/'),
  },
  {
    href: '/analysis',
    label: 'Analysis',
    match: (path) => path === '/analysis' || path.startsWith('/analysis/'),
  },
  {
    href: 'https://github.com/Thespaceblade/F1-Corner-Analysis',
    label: 'Source',
    match: () => false,
    external: true,
  },
]

export default function AppNav({ contextLabel, variant = 'page' }: AppNavProps) {
  const pathname = usePathname()
  const onHome = pathname === '/'
  const isOverlay = variant === 'overlay'

  // Below 768px the links collapse into a menu opened by the toggle button.
  const [menuOpen, setMenuOpen] = useState(false)
  const barRef = useRef<HTMLDivElement>(null)
  const toggleRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    setMenuOpen(false)
  }, [pathname])

  useEffect(() => {
    if (!menuOpen) return
    const onPointerDown = (event: PointerEvent) => {
      if (!barRef.current?.contains(event.target as Node)) setMenuOpen(false)
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      setMenuOpen(false)
      toggleRef.current?.focus()
    }
    document.addEventListener('pointerdown', onPointerDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('pointerdown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [menuOpen])

  const inner = (
    <div className="app-topbar-inner">
      <div className="app-topbar-left">
        <Link href="/" className="app-topbar-brand" aria-label="F1 Corner Analysis home">
          <Image
            src="/logos/f1-corner-analysis.png"
            alt=""
            width={28}
            height={28}
            className="object-contain"
            priority={isOverlay}
          />
          <span className={onHome ? 'is-home' : undefined}>F1 Corner Analysis</span>
        </Link>

        {contextLabel && !isOverlay && (
          <>
            <span className="app-topbar-slash" aria-hidden="true">
              /
            </span>
            <span className="app-topbar-context">{contextLabel}</span>
          </>
        )}
      </div>

      <button
        ref={toggleRef}
        type="button"
        className="app-topbar-toggle"
        aria-label={menuOpen ? 'Close menu' : 'Open menu'}
        aria-expanded={menuOpen}
        aria-controls="app-topbar-menu"
        onClick={() => setMenuOpen((open) => !open)}
      >
        {menuOpen ? <X size={22} aria-hidden="true" /> : <Menu size={22} aria-hidden="true" />}
      </button>

      <nav
        id="app-topbar-menu"
        aria-label="Primary"
        className={`app-topbar-links ${menuOpen ? 'is-open' : ''}`}
      >
        {links.map((link) => {
          const active = !link.external && link.match(pathname)
          if (link.external) {
            return (
              <a
                key={link.href}
                href={link.href}
                target="_blank"
                rel="noopener noreferrer"
                className="app-topbar-link"
                onClick={() => setMenuOpen(false)}
              >
                {link.label}
              </a>
            )
          }
          return (
            <Link
              key={link.href}
              href={link.href}
              className={`app-topbar-link ${active ? 'is-active' : ''}`}
              aria-current={active ? 'page' : undefined}
              onClick={() => setMenuOpen(false)}
            >
              {link.label}
            </Link>
          )
        })}
      </nav>
    </div>
  )

  return (
    <div ref={barRef} className={`app-topbar ${isOverlay ? 'app-topbar--overlay' : 'app-topbar--page'}`}>
      {inner}
    </div>
  )
}
