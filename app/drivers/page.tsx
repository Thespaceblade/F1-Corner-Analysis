import DriversPage from '../../components/DriversPage'
import { pageMetadata, sectionPages } from '../../lib/sitePages'

export const metadata = pageMetadata(sectionPages.drivers)

export default function DriversRoutePage() {
  return <DriversPage />
}
