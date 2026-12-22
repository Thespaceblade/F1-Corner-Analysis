/**
 * The chatbot's loop: the model picks data tools, we run them, and it writes
 * the answer from what came back. A second pass then checks that answer
 * against the same data, because the model misreads tables it was just given.
 */

import type { ChatCompletionMessageParam } from 'openai/resources/chat/completions'
import { completeChat, type CompleteChat } from './llm'
import { buildSystemPrompt, CHECK_PROMPT, FOLLOW_UP_MARKER } from './prompts'
import { runTool, toolDefinitions } from './tools'
import type { ChatMessage, ChatRequest, ChatResponse } from './types'

const MAX_TOOL_TURNS = 4
const MAX_CALLS_PER_TURN = 6
const MAX_HISTORY = 8
const MAX_HISTORY_CHARS = 1500

function recentHistory(history: ChatMessage[] = []): ChatCompletionMessageParam[] {
  return history.slice(-MAX_HISTORY).map((message) => ({
    role: message.role,
    content: message.content.slice(0, MAX_HISTORY_CHARS),
  }))
}

/** Split the follow-up line off the reply. */
export function parseReply(text: string): { answer: string; followUpSuggestions: string[] } {
  const at = text.lastIndexOf(FOLLOW_UP_MARKER)
  if (at === -1) return { answer: text.trim(), followUpSuggestions: [] }
  return {
    answer: text.slice(0, at).replace(/[\s*_-]+$/, '').trim(),
    followUpSuggestions: text
      .slice(at + FOLLOW_UP_MARKER.length)
      .split(/[|\n]/)
      .map((part) => part.replace(/^[\s*_\-\d.]+|[\s*_]+$/g, ''))
      .filter(Boolean)
      .slice(0, 2),
  }
}

/** The draft with its claims corrected, or the draft itself if the check fails. */
async function checkDraft(query: string, data: string[], draft: string, complete: CompleteChat): Promise<string> {
  try {
    const reply = await complete(
      [
        { role: 'system', content: CHECK_PROMPT },
        { role: 'user', content: `Question: ${query}\n\nData:\n${data.join('\n\n')}\n\nDraft answer:\n${draft}` },
      ],
      [],
      false,
    )
    return reply.content?.trim() || draft
  } catch (error) {
    console.warn('[chat] answer check failed:', error instanceof Error ? error.message : error)
    return draft
  }
}

export async function answerQuestion(request: ChatRequest, complete: CompleteChat = completeChat): Promise<ChatResponse> {
  const messages: ChatCompletionMessageParam[] = [
    { role: 'system', content: buildSystemPrompt(request.page) },
    ...recentHistory(request.history),
    { role: 'user', content: request.query },
  ]
  const sources = new Set<string>()
  const data: string[] = []

  for (let turn = 0; ; turn += 1) {
    const reply = await complete(messages, toolDefinitions, turn < MAX_TOOL_TURNS)
    const calls = reply.tool_calls ?? []
    if (!calls.length || turn >= MAX_TOOL_TURNS) {
      const draft = reply.content ?? ''
      if (!parseReply(draft).answer) throw new Error('The model returned an empty answer')
      const { answer, followUpSuggestions } = parseReply(data.length ? await checkDraft(request.query, data, draft, complete) : draft)
      return { answer, sources: Array.from(sources), followUpSuggestions }
    }

    messages.push({ role: 'assistant', content: reply.content, tool_calls: calls })
    const outcomes = await Promise.all(
      calls.map(async (call, index) => {
        if (call.type !== 'function') return { id: call.id, content: 'Error: unsupported tool type.', source: null }
        if (index >= MAX_CALLS_PER_TURN) return { id: call.id, content: 'Error: too many lookups at once.', source: null }
        return { id: call.id, ...(await runTool(call.function.name, call.function.arguments)) }
      }),
    )
    for (const outcome of outcomes) {
      messages.push({ role: 'tool', tool_call_id: outcome.id, content: outcome.content })
      if (outcome.source) {
        sources.add(outcome.source)
        data.push(outcome.content)
      }
    }
  }
}
