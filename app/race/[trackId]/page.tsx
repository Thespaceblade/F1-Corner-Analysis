import type { Metadata } from 'next'
import { notFound } from 'next/navigation'
import ClientPage from '../../../components/ClientPage'
import { racePages, pageMetadata } from '../../../lib/sitePages'

type RaceTrackPageProps = {
  params: Promise<{ trackId: string }>
}

export function generateStaticParams() {
  return [...racePages.keys()].map((trackId) => ({ trackId }))
}

export async function generateMetadata({ params }: RaceTrackPageProps): Promise<Metadata> {
  const page = racePages.get((await params).trackId)
  return page ? pageMetadata(page) : {}
}

export default async function RaceTrackPage({ params }: RaceTrackPageProps) {
  const { trackId } = await params
  if (!racePages.get(trackId)) notFound()
  return <ClientPage trackId={trackId} />
}
