import DriverDetailPage from '../../../components/DriverDetailPage'

type DriverDetailRouteProps = {
  params: Promise<{ driverCode: string }>
}

export default async function DriverDetailRoutePage({ params }: DriverDetailRouteProps) {
  const { driverCode } = await params
  return <DriverDetailPage driverCode={driverCode} />
}
