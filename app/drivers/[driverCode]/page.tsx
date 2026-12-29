import type { Metadata } from 'next'
import { notFound } from 'next/navigation'
import DriverDetailPage from '../../../components/DriverDetailPage'
import { driverPages, getDriverPage, pageMetadata } from '../../../lib/sitePages'

type DriverDetailRouteProps = {
  params: Promise<{ driverCode: string }>
}

export function generateStaticParams() {
  return [...driverPages.keys()].map((driverCode) => ({ driverCode }))
}

export async function generateMetadata({ params }: DriverDetailRouteProps): Promise<Metadata> {
  const page = getDriverPage((await params).driverCode)
  return page ? pageMetadata(page) : {}
}

export default async function DriverDetailRoutePage({ params }: DriverDetailRouteProps) {
  const { driverCode } = await params
  if (!getDriverPage(driverCode)) notFound()
  return <DriverDetailPage driverCode={driverCode} />
}
