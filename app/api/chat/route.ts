import { NextRequest, NextResponse } from 'next/server'
import { RateLimitError } from 'openai'
import { answerQuestion } from '../../../lib/chatbot/agent'
import { isLlmConfigured } from '../../../lib/chatbot/llm'
import type { ChatError, ChatMessage, ChatRequest, PageContext } from '../../../lib/chatbot/types'

// Mark this route as dynamic to prevent static generation
export const dynamic = 'force-dynamic'

const MAX_QUESTION_CHARS = 600

function fail(status: number, error: string, message: string) {
  return NextResponse.json({ error, message } satisfies ChatError, { status })
}

function cleanHistory(value: unknown): ChatMessage[] {
  if (!Array.isArray(value)) return []
  return value.filter(
    (item): item is ChatMessage =>
      (item?.role === 'user' || item?.role === 'assistant') && typeof item.content === 'string',
  )
}

function cleanPage(value: unknown): PageContext | undefined {
  if (!value || typeof value !== 'object') return undefined
  const page = value as Record<string, unknown>
  const text = (item: unknown) => (typeof item === 'string' && item ? item.slice(0, 40) : undefined)
  return {
    track: text(page.track),
    session: text(page.session),
    year: typeof page.year === 'number' && page.year > 0 ? page.year : undefined,
    drivers: Array.isArray(page.drivers)
      ? page.drivers.map(text).filter((code): code is string => Boolean(code)).slice(0, 6)
      : undefined,
  }
}

export async function POST(request: NextRequest) {
  let body: Partial<ChatRequest> | null
  try {
    body = (await request.json()) as Partial<ChatRequest> | null
  } catch {
    return fail(400, 'Invalid request', 'The request was not valid JSON.')
  }

  const query = typeof body?.query === 'string' ? body.query.trim() : ''
  if (!query) return fail(400, 'Invalid request', 'Type a question first.')
  if (query.length > MAX_QUESTION_CHARS) {
    return fail(400, 'Invalid request', `Keep questions under ${MAX_QUESTION_CHARS} characters.`)
  }
  if (!isLlmConfigured()) {
    console.error('[chat] AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_DEPLOYMENT are not set')
    return fail(503, 'Not configured', 'The assistant is not set up on this server.')
  }

  try {
    const response = await answerQuestion({ query, history: cleanHistory(body?.history), page: cleanPage(body?.page) })
    return NextResponse.json(response)
  } catch (error) {
    if (error instanceof RateLimitError) {
      return fail(429, 'Busy', 'The assistant is busy right now. Try again in a minute.')
    }
    console.error('[chat] Failed to answer:', error)
    return fail(500, 'Internal error', 'Something went wrong while answering. Please try again.')
  }
}
