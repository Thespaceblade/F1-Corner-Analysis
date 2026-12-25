import assert from 'node:assert/strict'
import { answerQuestion, parseReply } from '../lib/chatbot/agent.ts'
import { buildSystemPrompt } from '../lib/chatbot/prompts.ts'
import { reliableClasses } from '../lib/chatbot/tools/analytics.ts'
import { runTool, toolDefinitions } from '../lib/chatbot/tools/index.ts'
import { qualifyingGap } from '../lib/chatbot/tools/season.ts'
import { dropMisplaced, fastestLapCorners, joinGroups } from '../lib/chatbot/tools/session.ts'
import { cornerGroups, findRound, resolveDriver, resolveTeam, versusLines } from '../lib/chatbot/tools/shared.ts'
import season from '../public/data/season-cache/2025.json'

async function check(name, fn) {
  await fn()
  console.log(`ok - ${name}`)
}

const call = (name, args) => runTool(name, JSON.stringify(args))
/** Rows of a tool's pipe table, keyed by the first column. */
function rows(content, header) {
  const lines = content.split('\n')
  const start = lines.findIndex((line) => line.startsWith(header))
  const keys = lines[start].split('|')
  const out = {}
  for (const line of lines.slice(start + 1)) {
    if (!line.includes('|')) break
    const cells = line.split('|')
    out[cells[0]] = Object.fromEntries(keys.map((key, index) => [key, cells[index]]))
  }
  return out
}

/** Race wins of one driver over another in 2025 when both finished, counted from the results.
 *  Not hardcoded: a later correction to one result (say, retired to finished) moves it. */
function raceRecord(a, b) {
  const record = { won: 0, lost: 0 }
  for (const { results } of season.rounds) {
    const [mine, theirs] = [a, b].map((code) => results.find((result) => result.driverCode === code && result.status === 'Finished'))
    if (mine && theirs) record[mine.position < theirs.position ? 'won' : 'lost'] += 1
  }
  return record
}

await check('names people use find the right round', () => {
  const cases = [
    [2025, 'Silverstone', 'great-britain'], [2025, 'Spa', 'belgium'], [2025, 'São Paulo GP', 'brazil'],
    [2025, 'Monza', 'italy'], [2025, 'Imola', 'emilia-romagna'], [2025, '8', 'monaco'], [2025, 'COTA', 'united-states'],
    [2025, 'Spain', 'spain'], [2026, 'Monaco Grand Prix', 'monaco'], [2026, 'Sepang', 'bahrain'], [2026, 'Las Vegas', 'las-vegas'],
    [2025, 'last', 'abu-dhabi'],
  ]
  for (const [year, text, id] of cases) assert.equal(findRound(year, text)?.id, id, `${year} ${text}`)
  // Two 2026 races were in Spain, so the model has to ask or choose.
  assert.equal(findRound(2026, 'Spain'), null)
  assert.equal(findRound(2025, 'Sepang'), null)
})

await check('renamed teams resolve under either name', () => {
  assert.equal(resolveTeam('Sauber', 2026), 'audi')
  assert.equal(resolveTeam('Audi', 2025), 'stake')
  assert.equal(resolveTeam('RB', 2026), 'racing-bulls')
  assert.equal(resolveTeam('Red Bull', 2026), 'red-bull')
})

await check('drivers resolve from codes, surnames and first names', () => {
  assert.equal(resolveDriver('ver'), 'VER')
  assert.equal(resolveDriver('Norris'), 'NOR')
  assert.equal(resolveDriver('Lewis Hamilton'), 'HAM')
  assert.throws(() => resolveDriver('Schumacher'), /No driver/)
})

await check('season totals match the season cache', async () => {
  const drivers = rows((await call('compare_drivers', { year: 2025 })).content, 'driver|')
  const norris = drivers['Lando Norris (NOR)']
  assert.equal(Number(norris.points), season.drivers.NOR.totalPoints)
  assert.equal(Number(norris.wins), season.drivers.NOR.raceWins)
  const cars = (await call('compare_cars', { year: 2025 })).content
  assert.match(cars, new RegExp(`^McLaren: P1, ${season.teams.mclaren.totalPoints} points, wins ${season.teams.mclaren.totalWins}, `, 'm'))
})

await check('teammate records are sentences that mirror each other', async () => {
  const { content } = await call('compare_drivers', { year: 2025, drivers: ['NOR', 'PIA'] })
  const { won, lost } = raceRecord('NOR', 'PIA')
  assert.match(content, new RegExp(`^Lando Norris \\(NOR\\) against Oscar Piastri \\(PIA\\): won qualifying 13-11, won races ${won}-${lost}, typically 0\\.030s faster`, 'm'))
  assert.match(content, new RegExp(`^Oscar Piastri \\(PIA\\) against Lando Norris \\(NOR\\): lost qualifying 11-13, lost races ${lost}-${won}, typically 0\\.030s slower`, 'm'))
})

await check('overrated and underrated candidates follow the teammate record', async () => {
  const { content } = await call('compare_drivers', { year: 2026 })
  const line = (start) => content.split('\n').find((text) => text.startsWith(start))
  assert.match(line('Beat the teammate in both'), /Bearman/)
  assert.match(line('Lost to the teammate in both'), /Russell/)
  // Hamilton lost qualifying and won races. Tsunoda only met a teammate three times.
  assert.doesNotMatch(line('Beat the teammate in both') + line('Lost to the teammate in both'), /Hamilton|Tsunoda/)
})

await check('drivers without a time do not skew the teammate average', async () => {
  // Corrected data can move these averages, but no real grid has more than 22 places.
  const { content } = await call('compare_drivers', { year: 2026, drivers: ['VER'] })
  const [, own, mate] = content.match(/average qualifying position ([\d.]+) to ([\d.]+)/)
  assert.ok(Number(own) < 22 && Number(mate) < 22, `${own} to ${mate}`)
})

await check('two way comparisons say who is ahead, including where lower is better', async () => {
  const { content } = await call('compare_drivers', { year: 2025, drivers: ['Norris', 'Verstappen'] })
  const [norris, verstappen] = ['Lando Norris (NOR)', 'Max Verstappen (VER)'].map((name) => content.split('\n').find((line) => line.startsWith(`${name} is better on`)))
  assert.match(norris, /points \(423 against 421\)/)
  assert.match(verstappen, /wins \(8 against 7\)/)
  const { NOR, VER } = season.drivers
  if (NOR.dnfs > VER.dnfs) assert.ok(verstappen.includes(`fewer DNFs (${VER.dnfs} against ${NOR.dnfs})`), verstappen)
  else assert.match(content, new RegExp(`^Level, .*fewer DNFs \\(${VER.dnfs} each\\)`, 'm'))
  assert.doesNotMatch(norris, /DNFs/)
  // Their own record, not the one of Norris against Piastri.
  const { won, lost } = raceRecord('NOR', 'VER')
  assert.ok(won > lost && norris.includes(`races against each other when both finished (${won} against ${lost})`), norris)
  const cars = (await call('compare_cars', { year: 2026, teams: ['Mercedes', 'red bull'] })).content
  assert.match(cars, /^Mercedes is better on: .*Fewest DNFs \(4 against 6\)/m)
})

await check('the 2025 title story names the right leaders and champion', async () => {
  const { content } = await call('season_summary', { year: 2025 })
  assert.match(content, /Champions: Lando Norris \(NOR\) and McLaren/)
  assert.match(content, /Lando Norris \(NOR\) after rounds 1 to 4, then Oscar Piastri \(PIA\) after rounds 5 to 19, then Lando Norris \(NOR\) after rounds 20 to 24\. Nobody else led/)
  assert.match(content, /Biggest lead: Oscar Piastri \(PIA\) by 34 points over Lando Norris \(NOR\), after round 15/)
  assert.match(content, /Lando Norris \(NOR\) won the title by 2/)
})

await check('near ties give neither side the lead', async () => {
  const metrics = [
    { name: 'Fast corners', value: (row) => row.fast, better: 'higher', tie: 0.5 },
    { name: 'Wins', value: (row) => row.wins, better: 'higher' },
  ]
  assert.deepEqual(versusLines({ id: 'A', fast: 6.8, wins: 2 }, { id: 'B', fast: 6.5, wins: 2 }, (row) => row.id, metrics), [
    'A is better on: nothing here.',
    'B is better on: nothing here.',
    'Level, so neither is better on: Fast corners; Wins (2 each).',
  ])
})

await check('car comparisons put the season before alongside', async () => {
  const cars = (await call('compare_cars', { year: 2026 })).content
  assert.match(cars, /^McLaren: P4, 484 points, wins 3, .*In 2025: P1, 833 points, wins 14, .*Lost 349 points\.$/m)
  assert.match(cars, /^Racing Bulls: P5, .*In 2025: P6, 92 points/m)
  assert.match(cars, /^Audi: P8, .*In 2025: P9, 70 points/m)
})

await check('teammates are also compared head to head', async () => {
  const { content } = await call('compare_drivers', { year: 2026, drivers: ['Hamilton', 'Leclerc'] })
  assert.match(content, /^Charles Leclerc \(LEC\) is better on: .*qualifying against each other \(13 against 10\)/m)
  assert.match(content, /^Lewis Hamilton \(HAM\) is better on: .*races against each other when both finished \(10 against 9\)/m)
})

await check('season totals share a place when level', async () => {
  const { content } = await call('season_summary', { year: 2025 })
  assert.match(content, /^Wins among the top five, best first: Max Verstappen \(VER\) 8, Lando Norris \(NOR\) and Oscar Piastri \(PIA\) 7 each/m)
  assert.match(content, /without ever leading: Max Verstappen/)
})

await check('rookies come from earlier starts, and nobody else is listed', async () => {
  const names = async (year) => Object.keys(rows((await call('compare_rookies', { year })).content, 'driver|')).join(', ')
  assert.match(await names(2026), /Arvid Lindblad/)
  assert.doesNotMatch(await names(2026), /Hadjar|Antonelli|Perez/)
  assert.match(await names(2025), /Hadjar/)
  assert.match(await names(2025), /Bearman/)
  assert.doesNotMatch(await names(2025), /Lawson|Colapinto/)
  assert.match((await call('compare_rookies', { year: 2024 })).content, /^Error: .*cannot tell/)
})

await check('turns too close to separate are read as one corner', () => {
  const groups = cornerGroups(2026, 'monaco')
  assert.deepEqual(groups.filter((group) => group.length > 1), [[10, 11], [13, 14], [15, 16, 17]])
  assert.equal(groups.flat().length, 19)
  const joined = joinGroups(new Map([[9, { min: 150 }], [10, { min: 101 }], [11, { min: 90 }]]), [[9], [10, 11]])
  assert.deepEqual([...joined].map(([number, pass]) => [number, pass.min]), [[9, 150], [10, 90]])
})

await check('a straight read as a corner is dropped', () => {
  const lap = (...passes) => new Map(passes.map(([apex, min], index) => [index + 1, { apex, min }]))
  const usual = () => lap([500, 230], [900, 120], [1500, 165], [2100, 90], [3000, 200])
  const drivers = [usual(), usual(), usual(), usual(),
    lap([500, 230], [900, 120], [1510, 280], [2100, 90], [3000, 200]), // right place, impossible speed
    lap([500, 230], [900, 120], [1500, 165], [2230, 95], [3000, 210]), // wrong place
    lap([500, 230], [900, 120], [1500, 165], [2230, 279], [3130, 300])] // whole lap out of step
  dropMisplaced(drivers)
  assert.deepEqual(drivers.map((corners) => [...corners.keys()].join('')), ['12345', '12345', '12345', '12345', '1245', '1235', ''])
})

await check('corner speeds that differ too much between teammates are not used', () => {
  const rows = (speedClass, gap) => [1, -1].map((side) => ({ driver: 'X', speedClass, zones: 50, minSpeedVsMate: gap * side }))
  assert.deepEqual(reliableClasses([...rows('slow', 0.5), ...rows('medium', 1.5), ...rows('fast', 7)]), ['slow', 'medium'])
})

await check('season tools answer the questions the model got wrong', async () => {
  const text = async (name, args) => (await call(name, args)).content
  assert.match(await text('compare_cars', { year: 2026 }), /^Most DNFs, worst first: Aston Martin 23, Cadillac 17/m)
  assert.match(await text('compare_drivers', { year: 2026, drivers: ['ANT', 'VER'] }), /^Max Verstappen \(VER\) is better on: .*won against their own teammates \(\d+% against \d+%\)/m)
  assert.match(await text('compare_drivers', { year: 2026, drivers: ['Russell'] }), /Russell \(RUS\) lost to the teammate in both/)
  assert.match(await text('compare_drivers', { year: 2026 }), /Scored no points all season, worst average finish first: Valtteri Bottas/)
  assert.match(await text('compare_drivers', { year: 2026, drivers: ['Verstappen'] }), /Verstappen \(VER\) was P2\. Top three: 1\. Kimi Antonelli/)
  const williams = await text('compare_cars', { year: 2026, teams: ['Williams', 'Williams'] })
  assert.match(williams, /^The 2025 Williams is better on: .*Raw qualifying pace \(0\.93% off against 2\.51% off\)/m)
  assert.match(await text('season_summary', { year: 2025 }), /The lead changed hands 2 times, after rounds 5 and 20\./)
})

await check('qualifying gaps use the last segment both drivers set a time in', () => {
  const a = { q1Time: 80, q2Time: 79, q3Time: 78 }
  assert.equal(qualifyingGap(a, { q1Time: 81, q2Time: 80.5, q3Time: null }), -1.5)
  assert.equal(qualifyingGap(a, { q1Time: null, q2Time: null, q3Time: null }), null)
})

await check('corner speeds come from the fastest lap, at the slowest point', () => {
  const lap = (lapNumber, lapTimeSeconds) => ({ driver: 'VER', lapNumber, lapTimeSeconds })
  const corner = (lapNumber, minSpeed) => ({ lapNumber, cornerNumber: 1, minSpeed, entrySpeed: 200, exitSpeed: 150, brakingDistance: 20 })
  const result = fastestLapCorners({
    laps: [lap(1, 80), lap(2, 78), lap(3, 77)],
    // Lap 3 is quicker but has no telemetry. Lap 2's corner is split in two.
    corners: { VER: [corner(1, 90), corner(2, 140), corner(2, 101)] },
  })
  assert.equal(result.get('VER').lap.lapNumber, 2)
  assert.equal(result.get('VER').corners.get(1).min, 101)
})

await check('bad tool calls come back as errors the model can read', async () => {
  for (const [name, args] of [['compare_cars', { year: 2019 }], ['race_weekend', { round: 'Narnia' }], ['nope', {}], ['constructor', {}]]) {
    const result = await call(name, args)
    assert.match(result.content, /^Error: /)
    assert.equal(result.source, null)
  }
  assert.match((await runTool('compare_cars', '{bad')).content, /^Error: /)
})

await check('follow-ups are split from the answer', () => {
  assert.deepEqual(parseReply('Mercedes.\n\nNEXT: Why? | Who was second?'), { answer: 'Mercedes.', followUpSuggestions: ['Why?', 'Who was second?'] })
  assert.deepEqual(parseReply('Mercedes.\n**NEXT:** 1. Why?'), { answer: 'Mercedes.', followUpSuggestions: ['Why?'] })
  assert.deepEqual(parseReply('Mercedes.'), { answer: 'Mercedes.', followUpSuggestions: [] })
})

await check('the loop runs tools, feeds results back and credits them', async () => {
  const seen = []
  const model = async (messages, tools, allowTools) => {
    seen.push(messages.map((message) => message.role))
    assert.equal(tools, toolDefinitions)
    assert.equal(allowTools, true)
    if (seen.length === 1) {
      return { role: 'assistant', content: null, tool_calls: [
        { id: 'a', type: 'function', function: { name: 'compare_cars', arguments: '{"year":2025}' } },
        { id: 'b', type: 'function', function: { name: 'compare_drivers', arguments: '{"year":1950}' } },
      ] }
    }
    assert.match(messages.at(-2).content, /McLaren/)
    assert.match(messages.at(-1).content, /^Error/)
    return { role: 'assistant', content: 'McLaren.\nNEXT: Why? | Who won?' }
  }
  const reply = await answerQuestion({ query: 'Best car?', history: [{ role: 'user', content: 'hi' }, { role: 'assistant', content: 'hello' }] }, model)
  assert.deepEqual(reply, { answer: 'McLaren.', sources: ['Car comparison'], followUpSuggestions: ['Why?', 'Who won?'] })
  assert.deepEqual(seen[1], ['system', 'user', 'assistant', 'user', 'assistant', 'tool', 'tool'])
})

await check('a model that never stops calling tools is cut off', async () => {
  let turns = 0
  const model = async (_messages, _tools, allowTools) => {
    turns += 1
    return allowTools
      ? { role: 'assistant', content: null, tool_calls: [{ id: String(turns), type: 'function', function: { name: 'season_summary', arguments: '{}' } }] }
      : { role: 'assistant', content: 'Done.' }
  }
  assert.equal((await answerQuestion({ query: 'Loop' }, model)).answer, 'Done.')
  assert.equal(turns, 5)
})

await check('the page only fills gaps in the question', () => {
  assert.match(buildSystemPrompt({ track: 'monaco', year: 2025, session: 'Q', drivers: ['VER'] }), /race monaco; season 2025; session Q; drivers VER/)
  assert.doesNotMatch(buildSystemPrompt({ track: '', drivers: [] }), /has this open/)
})
