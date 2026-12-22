import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { normalizeRaceStatus } from '../lib/raceStatus.ts'

const cases = {
  Finished: ['Finished', 'Lapped', '+1 Lap', '+2 Laps', '', null, undefined],
  DNF: ['Retired', 'Engine', 'Collision', 'Not classified', 'DNF'],
  DNS: ['Did not start', 'Withdrew', 'DNS'],
  DSQ: ['Disqualified', 'DSQ'],
}
for (const [expected, inputs] of Object.entries(cases)) {
  for (const input of inputs) assert.equal(normalizeRaceStatus(input), expected, String(input))
}
console.log('ok - race statuses map to the four the stats use')

// The deployed site reads these files, so check their totals against their own race results.
const cacheDir = new URL('../public/data/season-cache/', import.meta.url)
for (const file of readdirSync(cacheDir).filter((name) => name.endsWith('.json'))) {
  const season = JSON.parse(readFileSync(new URL(file, cacheDir), 'utf8'))
  for (const [code, driver] of Object.entries(season.drivers)) {
    const results = season.rounds.flatMap((r) => r.results.filter((e) => e.driverCode === code))
    for (const { status } of results) {
      assert.ok(status in cases, `${file} ${code}: unexpected race status "${status}"`)
    }
    const finishes = results.filter((r) => r.status === 'Finished').map((r) => r.position)
    const average = finishes.length ? finishes.reduce((a, b) => a + b, 0) / finishes.length : null
    const label = `${file} ${code}`
    assert.equal(driver.dnfs, results.filter((r) => r.status === 'DNF').length, `${label} DNFs`)
    assert.equal(driver.raceStarts, results.filter((r) => r.status !== 'DNS').length, `${label} starts`)
    assert.equal(driver.racesFinished, finishes.length, `${label} finishes`)
    assert.equal(driver.averageFinishPosition, average, `${label} average finish`)
  }
}
console.log('ok - season caches agree with their race results')
