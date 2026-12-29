import TrackSelectorPage from '../../components/TrackSelectorPage'
import { pageMetadata, sectionPages } from '../../lib/sitePages'

export const metadata = pageMetadata(sectionPages.circuits)

export default function RaceIndexPage() {
  return <TrackSelectorPage />
}
