/** The tools the chatbot's model can call, and how to run one. */

import type { ChatCompletionTool } from 'openai/resources/chat/completions'
import { corneringStyle, qualifyingModel, tyreWear } from './analytics'
import { circuitHistory, compareCars, compareDriversSeason, compareRookies, driverResults, raceWeekend, seasonSummary } from './season'
import { cornerSpeeds, sessionPace, sprintResults } from './session'
import { ToolInputError, type ToolArgs } from './shared'

type Tool = {
  /** How the answer credits this lookup. */
  label: string
  description: string
  parameters: Record<string, object>
  required?: string[]
  run: (args: ToolArgs) => Promise<string>
}

const year = { type: 'integer', description: 'Season. Leave it out for "this year", "this season" or when no year is given: that means the latest one.' }
const race = { type: 'string', description: 'Race by name, city, circuit or round number, or "last".' }
const drivers = { type: 'array', items: { type: 'string' }, description: 'Driver codes or names. Leave out for everyone.' }
const span = {
  from_round: { type: 'integer', description: 'First round, for part of a season.' },
  to_round: { type: 'integer', description: 'Last round, for part of a season.' },
}
const session = { type: 'string', enum: ['Q', 'R', 'SQ', 'S'], description: 'Q qualifying, R race, SQ sprint qualifying, S sprint.' }

const TOOLS: Record<string, Tool> = {
  compare_cars: {
    label: 'Car comparison',
    description: 'Every team in a season ranked on points, wins, poles, reliability, raw qualifying pace, corner speed and tyre wear, plus where each stood the season before. Use for which car or team was best, or why one rose or fell. Give two teams to learn where each is better.',
    parameters: { year, teams: { type: 'array', items: { type: 'string' }, description: 'Two teams to compare, or one to set it against its own season before. Leave out to rank everyone.' }, ...span },
    run: compareCars,
  },
  compare_drivers: {
    label: 'Driver comparison',
    description: 'Drivers over a season: points, wins, poles, averages, DNFs, and how each did against the teammate. The teammate record is always included, so to judge one driver pass only that driver and never guess who the teammate is. For "still the best" pass no drivers. Use for best, worst or overrated driver, standings, and teammate battles. Does not know who is a rookie.',
    parameters: { year, drivers, ...span },
    run: compareDriversSeason,
  },
  compare_rookies: {
    label: 'Rookie comparison',
    description: 'The rookies of a season and how each did. The only source for any question about rookies.',
    parameters: { year },
    run: compareRookies,
  },
  season_summary: {
    label: 'Season summary',
    description: 'Champions, who led the points when, and the winner, pole and fastest lap at every round. Use for how a title fight went, or who won where.',
    parameters: { year },
    run: seasonSummary,
  },
  driver_results: {
    label: 'Results by round',
    description: 'Grid, finish and points at every round for one driver, or two with their head to head.',
    parameters: { year, drivers: { ...drivers, description: 'One or two drivers.' }, ...span },
    required: ['drivers'],
    run: driverResults,
  },
  race_weekend: {
    label: 'Race result',
    description: 'Race and qualifying classification for one Grand Prix. No tyre or strategy data.',
    parameters: { year, round: race },
    required: ['round'],
    run: raceWeekend,
  },
  sprint_result: {
    label: 'Sprint result',
    description: 'Classification of one sprint race.',
    parameters: { year, round: race },
    required: ['round'],
    run: sprintResults,
  },
  circuit_history: {
    label: 'Circuit history',
    description: 'Facts about a circuit and its podiums and poles since 2024.',
    parameters: { circuit: race },
    required: ['circuit'],
    run: circuitHistory,
  },
  lap_times_and_strategy: {
    label: 'Lap times and tyre stints',
    description: 'Best laps and sectors in one session. For a race (session R) also race pace, tyre stints and pit stop laps. The only source for tyre strategy questions.',
    parameters: { year, round: race, session, drivers },
    required: ['round', 'session'],
    run: sessionPace,
  },
  corner_speeds: {
    label: 'Corner telemetry',
    description: 'Corner speeds in one session of one race, not a season. With corner: every driver ranked there. With two drivers: compared corner by corner. With neither: fastest three at each corner.',
    parameters: { year, round: race, session, corner: { type: 'integer', description: 'Turn number.' }, drivers },
    required: ['round'],
    run: cornerSpeeds,
  },
  cornering_style: {
    label: 'Cornering profile',
    description: 'Season long corner speed and braking by driver in slow, medium and fast corners, against the field and the teammate.',
    parameters: { year, drivers },
    run: corneringStyle,
  },
  tyre_wear: {
    label: 'Tyre wear',
    description: 'Tyre degradation by compound and team over a season, or by compound at one race.',
    parameters: { year, round: race },
    run: tyreWear,
  },
  qualifying_model: {
    label: 'Qualifying pace model',
    description: "This site's machine learning model for qualifying: accuracy, what drives it, and predicted vs actual for one race.",
    parameters: { year, round: race },
    run: qualifyingModel,
  },
}

export const toolDefinitions: ChatCompletionTool[] = Object.entries(TOOLS).map(([name, tool]) => ({
  type: 'function',
  function: {
    name,
    description: tool.description,
    parameters: {
      type: 'object',
      properties: tool.parameters,
      required: tool.required ?? [],
      additionalProperties: false,
    },
  },
}))

export type ToolOutcome = { content: string; source: string | null }

/** Run one tool call. Problems come back as text so the model can correct itself or say so. */
export async function runTool(name: string, rawArgs: string): Promise<ToolOutcome> {
  const tool = Object.prototype.hasOwnProperty.call(TOOLS, name) ? TOOLS[name] : undefined
  if (!tool) return { content: `Error: no tool named ${name}.`, source: null }
  let args: ToolArgs
  try {
    args = JSON.parse(rawArgs || '{}') as ToolArgs
  } catch {
    return { content: 'Error: the arguments were not valid JSON.', source: null }
  }
  try {
    const content = await tool.run(args)
    return { content, source: tool.label }
  } catch (error) {
    if (error instanceof ToolInputError) return { content: `Error: ${error.message}`, source: null }
    console.error(`[chat] ${name}(${rawArgs}) failed:`, error)
    return { content: 'Error: this data could not be loaded right now.', source: null }
  }
}
