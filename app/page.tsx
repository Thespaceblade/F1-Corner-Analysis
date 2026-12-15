import HomePage from '../components/HomePage'
import { getLatestCompletedRace } from '../lib/latestRace'

export default function Page() {
  const latestRace = getLatestCompletedRace()
  if (!latestRace) {
    throw new Error('No completed round with race data and a track map in public/data')
  }
  return <HomePage latestRace={latestRace} />
}
