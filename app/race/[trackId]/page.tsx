import ClientPage from '../../../components/ClientPage'

type RaceTrackPageProps = {
  params: Promise<{ trackId: string }>
}

export default async function RaceTrackPage({ params }: RaceTrackPageProps) {
  const { trackId } = await params
  return <ClientPage trackId={trackId} />
}
