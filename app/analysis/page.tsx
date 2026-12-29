import AnalyticsPage from '../../components/AnalyticsPage'
import { pageMetadata, sectionPages } from '../../lib/sitePages'

export const metadata = pageMetadata(sectionPages.analysis)

export default function AnalysisRoutePage() {
  return <AnalyticsPage />
}
