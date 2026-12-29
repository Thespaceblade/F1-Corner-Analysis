import TeamsPage from '../../components/TeamsPage'
import { pageMetadata, sectionPages } from '../../lib/sitePages'

export const metadata = pageMetadata(sectionPages.teams)

export default function TeamsRoutePage() {
  return <TeamsPage />
}
