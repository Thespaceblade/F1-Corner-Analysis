import assert from 'node:assert/strict'
import { answerQuestion, parseReply } from '../lib/chatbot/agent.ts'
import { buildSystemPrompt } from '../lib/chatbot/prompts.ts'
import { runTool, toolDefinitions } from '../lib/chatbot/tools/index.ts'
import { qualifyingGap } from '../lib/chatbot/tools/season.ts'
import { fastestLapCorners, joinGroups } from '../lib/chatbot/tools/session.ts'
import { cornerGroups, findRound, resolveDriver } from '../lib/chatbot/tools/shared.ts'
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
  assert.match(cars, new RegExp(`^Points order: 1\\. McLaren ${season.teams.mclaren.totalPoints}, `, 'm'))
  assert.match(cars, new RegExp(`^Wins, best first: McLaren ${season.teams.mclaren.totalWins}, `, 'm'))
})

await check('teammate comparisons mirror each other', async () => {
  const drivers = rows((await call('compare_drivers', { year: 2025, drivers: ['NOR', 'PIA'] })).content, 'driver|')
  const [nor, pia] = [drivers['Lando Norris (NOR)'], drivers['Oscar Piastri (PIA)']]
  const swap = (text) => text.replace(/^(won|lost) (\d+)-(\d+)$/, (_, word, won, lost) => `${word === 'won' ? 'lost' : 'won'} ${lost}-${won}`)
  assert.equal(nor.quali_vs_mate, swap(pia.quali_vs_mate))
  assert.equal(nor.race_vs_mate, swap(pia.race_vs_mate))
  assert.equal(nor.pace_vs_mate, pia.pace_vs_mate.replace('slower', 'faster'))
})

await check('two way comparisons say who is ahead, including where lower is better', async () => {
  const { content } = await call('compare_drivers', { year: 2025, drivers: ['Norris', 'Verstappen'] })
  const [norris, verstappen] = ['Lando Norris (NOR)', 'Max Verstappen (VER)'].map((name) => content.split('\n').find((line) => line.startsWith(`${name} is better on`)))
  assert.match(norris, /points \(423 against 421\)/)
  assert.match(verstappen, /wins \(8 against 7\)/)
  assert.match(verstappen, /fewer DNFs \(1 against 2\)/)
  assert.doesNotMatch(norris, /DNFs/)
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
  const cars = (await call('compare_cars', { year: 2026, teams: ['Ferrari', 'Mercedes'] })).content
  assert.match(cars, /^Level, so neither is better on: .*Fast corner speed/m)
  assert.doesNotMatch(cars, /better on: .*orner speed \(/)
  assert.match(cars, /The season before, 2025: 1\. McLaren 833 points/)
})

await check('teammates are also compared head to head', async () => {
  const { content } = await call('compare_drivers', { year: 2026, drivers: ['Hamilton', 'Leclerc'] })
  assert.match(content, /^Charles Leclerc \(LEC\) is better on: .*qualifying head to head \(13 against 10\)/m)
  assert.match(content, /^Lewis Hamilton \(HAM\) is better on: .*race head to head when both finished \(10 against 9\)/m)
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
    if (!tools.length) {
      // The check sees the data that loaded and the draft, and can overrule it.
      assert.match(messages[1].content, /Best car\?[^]*Points order: 1\. McLaren[^]*Draft answer:\nFerrari\./)
      assert.doesNotMatch(messages[1].content, /Error:/)
      return { role: 'assistant', content: 'McLaren.\nNEXT: Why? | Who won?' }
    }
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
    return { role: 'assistant', content: 'Ferrari.\nNEXT: Why? | Who won?' }
  }
  const reply = await answerQuestion({ query: 'Best car?', history: [{ role: 'user', content: 'hi' }, { role: 'assistant', content: 'hello' }] }, model)
  assert.deepEqual(reply, { answer: 'McLaren.', sources: ['Car comparison'], followUpSuggestions: ['Why?', 'Who won?'] })
  assert.deepEqual(seen[1], ['system', 'user', 'assistant', 'user', 'assistant', 'tool', 'tool'])
})

await check('a failed check still returns the draft, and answers without data skip it', async () => {
  let turns = 0
  const model = (useTool) => async (_messages, tools) => {
    turns += 1
    if (!tools.length) throw new Error('rate limited')
    return useTool && turns === 1
      ? { role: 'assistant', content: null, tool_calls: [{ id: 'a', type: 'function', function: { name: 'compare_rookies', arguments: '{}' } }] }
      : { role: 'assistant', content: 'Lindblad.' }
  }
  assert.equal((await answerQuestion({ query: 'Rookie?' }, model(true))).answer, 'Lindblad.')
  assert.equal(turns, 3)
  turns = 0
  assert.equal((await answerQuestion({ query: 'DRS?' }, model(false))).answer, 'Lindblad.')
  assert.equal(turns, 1)
})

await check('a model that never stops calling tools is cut off', async () => {
  let turns = 0
  const model = async (_messages, tools, allowTools) => {
    if (!tools.length) return { role: 'assistant', content: 'Done.' }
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
