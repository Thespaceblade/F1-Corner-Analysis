import assert from 'node:assert/strict'
import { driverPages, getAllPages, getDriverPage, racePages, teamPages } from '../lib/sitePages.ts'

const pages = getAllPages()
for (const field of ['path', 'title', 'description']) {
  const values = pages.map((page) => page[field])
  const repeated = values.filter((value, i) => values.indexOf(value) !== i)
  assert.deepEqual(repeated, [], `each page has its own ${field}`)
}
console.log('ok - every page has its own address, title and description')

assert.equal(racePages.get('italy').title, 'Italian Grand Prix (Monza)')
assert.equal(racePages.get('bahrain').title, 'Bahrain Grand Prix (Sakhir)')
assert.equal(racePages.get('las-vegas').title, 'Las Vegas Grand Prix')
assert.equal(driverPages.get('VER').title, 'Max Verstappen F1 results')
assert.equal(teamPages.get('stake').title, 'Stake F1 results, 2024 to 2025')
console.log('ok - titles name the race, driver or team')

assert.equal(getDriverPage('ver').path, '/drivers/VER')
assert.equal(getDriverPage('ZZZ'), undefined)
assert.equal(racePages.get('monza'), undefined)
assert.equal(teamPages.get('constructor'), undefined)
console.log('ok - unknown drivers, teams and circuits have no page')
