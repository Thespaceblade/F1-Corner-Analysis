/**
 * Ask the chatbot real questions with the live model, to judge its answers.
 * Needs AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_DEPLOYMENT and `az login`. Set
 * DATA_SOURCE=parquet and PARQUET_BLOB_URL (or PARQUET_DIR) for session data.
 *
 *   npm run chat:try                      the default questions
 *   npm run chat:try -- "Who won Monza?"  your own
 *   SHOW_DATA=1 npm run chat:try          also print what the tools returned, and
 *                                         the draft when the check changed it
 */
import { answerQuestion, parseReply } from '../../lib/chatbot/agent.ts'
import { completeChat } from '../../lib/chatbot/llm.ts'

const DEFAULTS = [
  'Which car was the best this season?',
  'Which driver was the best?',
  'Who was better in 2025, Norris or Verstappen?',
  'Where did Ferrari lose out to Mercedes this year?',
  'Who was fastest through corner 8 in Monaco qualifying?',
  'Compare Verstappen and Norris through the corners in Monaco qualifying',
  'How did the 2025 title fight unfold?',
  'What tyre strategy won the last race?',
  'Which rookie impressed most this year?',
  'Who won the 1988 championship?',
  'What does DRS do?',
  'Can you write me a poem about cats?',
]

const asked = process.argv.slice(2)
for (const query of asked.length ? asked : DEFAULTS) {
  const calls = []
  let lookups = []
  let draft = ''
  const logged = async (...args) => {
    const checking = !args[1].length
    if (!checking) lookups = args[0].filter((message) => message.role === 'tool').map((message) => message.content)
    const reply = await completeChat(...args)
    if (!checking) draft = parseReply(reply.content ?? '').answer
    for (const call of reply.tool_calls ?? []) calls.push(`${call.function.name} ${call.function.arguments}`)
    return reply
  }
  const started = Date.now()
  console.log(`\n=== ${query}`)
  try {
    const reply = await answerQuestion({ query }, logged)
    console.log(`[${((Date.now() - started) / 1000).toFixed(1)} s] ${calls.join('; ') || 'no tools'}`)
    console.log(reply.answer)
    if (process.env.SHOW_DATA && draft !== reply.answer) console.log(`--- draft before the check\n${draft}`)
    if (process.env.SHOW_DATA) console.log(`--- data\n${lookups.join('\n---\n')}\n--- end data`)
    console.log(`Next: ${reply.followUpSuggestions.join(' | ') || 'none'}`)
  } catch (error) {
    console.log(`Failed: ${error instanceof Error ? error.message : error}`)
  }
}
