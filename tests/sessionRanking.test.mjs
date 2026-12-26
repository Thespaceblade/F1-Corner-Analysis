import assert from 'node:assert/strict'
import { getClassifiedDrivers } from '../lib/sessionRanking.ts'

const session = {
  qualifyingResults: [
    { position: 2, driverCode: 'nor' },
    { position: null, driverCode: 'STR' },
    { position: 1, driverCode: 'VER' },
  ],
  raceResults: [
    { position: 1, driverCode: 'ANT' },
    { position: 2, driverCode: 'VER' },
  ],
}

assert.deepEqual(getClassifiedDrivers(session, 'Q'), ['VER', 'NOR'])
assert.deepEqual(getClassifiedDrivers(session, 'SQ'), ['VER', 'NOR'])
assert.deepEqual(getClassifiedDrivers(session, 'R'), ['ANT', 'VER'])
assert.deepEqual(getClassifiedDrivers(session, 'S'), ['ANT', 'VER'])
assert.deepEqual(getClassifiedDrivers({ raceResults: [] }, 'R'), [])
assert.deepEqual(getClassifiedDrivers(null, 'Q'), [])
console.log('ok - drivers are ranked by the results of the chosen session')
