import SeasonPage from '../../components/SeasonPage'
import { pageMetadata, sectionPages } from '../../lib/sitePages'

export const metadata = pageMetadata(sectionPages.season)

export default function SeasonRoutePage() {
  return <SeasonPage />
}
