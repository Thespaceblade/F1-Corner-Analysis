import TeamDetailPage from '../../../components/TeamDetailPage'

type TeamDetailRouteProps = {
  params: Promise<{ teamId: string }>
}

export default async function TeamDetailRoutePage({ params }: TeamDetailRouteProps) {
  const { teamId } = await params
  return <TeamDetailPage teamId={teamId} />
}
