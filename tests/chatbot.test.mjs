import assert from 'node:assert/strict'
import { answerQuestion, parseReply } from '../lib/chatbot/agent.ts'
import { buildSystemPrompt } from '../lib/chatbot/prompts.ts'
import { runTool, toolDefinitions } from '../lib/chatbot/tools/index.ts'
import { qualifyingGap } from '../lib/chatbot/tools/season.ts'
import { fastestLapCorners } from '../lib/chatbot/tools/session.ts'
import { findRound, resolveDriver } from '../lib/chatbot/tools/shared.ts'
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
  const cars = rows((await call('compare_cars', { year: 2025 })).content, 'team|')
  assert.equal(Number(cars.McLaren.points), season.teams.mclaren.totalPoints)
  assert.equal(Number(cars.McLaren.wins), season.teams.mclaren.totalWins)
})

await check('teammate comparisons mirror each other', async () => {
  const drivers = rows((await call('compare_drivers', { year: 2025, drivers: ['NOR', 'PIA'] })).content, 'driver|')
  const [nor, pia] = [drivers['Lando Norris (NOR)'], drivers['Oscar Piastri (PIA)']]
  assert.equal(nor.quali_vs_mate, pia.quali_vs_mate.split('-').reverse().join('-'))
  assert.equal(Number(nor.gap_vs_mate), -Number(pia.gap_vs_mate))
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
