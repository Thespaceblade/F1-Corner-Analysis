import type { Metadata } from 'next'
import { notFound } from 'next/navigation'
import TeamDetailPage from '../../../components/TeamDetailPage'
import { teamPages, pageMetadata } from '../../../lib/sitePages'

type TeamDetailRouteProps = {
  params: Promise<{ teamId: string }>
}

export function generateStaticParams() {
  return [...teamPages.keys()].map((teamId) => ({ teamId }))
}

export async function generateMetadata({ params }: TeamDetailRouteProps): Promise<Metadata> {
  const page = teamPages.get((await params).teamId)
  return page ? pageMetadata(page) : {}
}

export default async function TeamDetailRoutePage({ params }: TeamDetailRouteProps) {
  const { teamId } = await params
  if (!teamPages.get(teamId)) notFound()
  return <TeamDetailPage teamId={teamId} />
}
