import './globals.css'
import React from 'react'
import { Barlow_Condensed, IBM_Plex_Mono, Sora } from 'next/font/google'
import JidBar from '../components/JidBar'
import { SITE_NAME, SITE_URL } from '../lib/sitePages'

const display = Barlow_Condensed({
  subsets: ['latin'],
  weight: ['600', '700'],
  variable: '--font-display',
  display: 'swap',
})

const body = Sora({
  subsets: ['latin'],
  weight: ['400', '500', '600'],
  variable: '--font-body',
  display: 'swap',
})

const mono = IBM_Plex_Mono({
  subsets: ['latin'],
  weight: ['400', '500'],
  variable: '--font-mono',
  display: 'swap',
})

const description =
  'Corner-by-corner Formula 1 telemetry, season standings and qualifying predictions, built on data from OpenF1, Jolpica and FastF1.'

export const metadata = {
  metadataBase: new URL(SITE_URL),
  // The site also answers at f1.jasonindata.com, so tell search engines which address is the main one.
  alternates: { canonical: './' },
  title: { default: 'Telapex · JasonInData', template: `%s | ${SITE_NAME}` },
  description,
  // Icons and share card in the shared JasonInData tile style.
  icons: {
    icon: [
      { url: '/icons/icon-32.png', sizes: '32x32', type: 'image/png' },
      { url: '/icons/icon-192.png', sizes: '192x192', type: 'image/png' },
      { url: '/icons/icon-512.png', sizes: '512x512', type: 'image/png' },
    ],
    apple: '/icons/apple-touch-icon.png',
  },
  openGraph: {
    title: 'Telapex',
    description,
    url: SITE_URL,
    siteName: 'JasonInData',
    images: [{ url: '/og.png', width: 1200, height: 630 }],
    type: 'website',
  },
  twitter: { card: 'summary_large_image', title: 'Telapex', description, images: ['/og.png'] },
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${display.variable} ${body.variable} ${mono.variable}`}>
      <body>
        <JidBar project="f1-corner-analysis" name="Telapex" theme="dark" />
        <div className="min-h-screen">{children}</div>
      </body>
    </html>
  )
}
