'use client'

import React, { useState, useRef, useEffect } from 'react'
import MarkdownMessage from './chatbot/MarkdownMessage'
import type { ChatError, ChatMessage, ChatResponse, PageContext } from '../lib/chatbot/types'

type Message = ChatMessage & {
  followUps?: string[]
  /** Shown to the visitor but never sent back to the model. */
  failed?: boolean
}

type ChatbotProps = {
  context?: PageContext
}

const STARTERS = [
  'Which car was the best this season?',
  'Who was the best driver this season?',
  'Who was fastest through corner 8 in Monaco qualifying?',
]

/** The conversation so far, without questions that got an error instead of an answer. */
function answeredTurns(messages: Message[]): ChatMessage[] {
  return messages
    .filter((message, index) => !message.failed && !messages[index + 1]?.failed)
    .map(({ role, content }) => ({ role, content }))
}

export default function Chatbot({ context }: ChatbotProps = {}) {
  const [isOpen, setIsOpen] = useState(false)
  const [messages, setMessages] = useState<Message[]>([])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }

  useEffect(() => {
    scrollToBottom()
  }, [messages, loading])

  useEffect(() => {
    if (isOpen && inputRef.current) {
      inputRef.current.focus()
    }
  }, [isOpen])

  const sendMessage = async (query: string) => {
    if (!query.trim() || loading) return

    setMessages((prev) => [...prev, { role: 'user', content: query }])
    setInput('')
    setLoading(true)

    try {
      const response = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query, history: answeredTurns(messages), page: context }),
      })
      if (!response.ok) {
        const problem = (await response.json().catch(() => null)) as ChatError | null
        throw new Error(problem?.message || 'The assistant is not responding. Please try again.')
      }
      const data = (await response.json()) as ChatResponse
      setMessages((prev) => [
        ...prev,
        { role: 'assistant', content: data.answer, followUps: data.followUpSuggestions },
      ])
    } catch (err) {
      const content = err instanceof Error ? err.message : 'Something went wrong. Please try again.'
      setMessages((prev) => [...prev, { role: 'assistant', content, failed: true }])
    } finally {
      setLoading(false)
    }
  }

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    sendMessage(input)
  }

  const handleSuggestionClick = (suggestion: string) => {
    sendMessage(suggestion)
  }

  const clearChat = () => {
    setMessages([])
  }

  const followUps = messages[messages.length - 1]?.followUps ?? []

  return (
    <>
      {/* Chatbot Toggle Button - fixed in bottom right corner, stays on screen */}
      <button
        onClick={() => setIsOpen(!isOpen)}
        className="fixed bottom-6 right-6 z-50 w-14 h-14 rounded-full bg-[var(--accent-clr)] text-white shadow-lg hover:shadow-xl transition-all duration-200 flex items-center justify-center hover:scale-110"
        aria-label="Toggle chatbot"
      >
        {isOpen ? (
          <svg
            className="w-6 h-6"
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={2}
              d="M6 18L18 6M6 6l12 12"
            />
          </svg>
        ) : (
          <svg
            className="w-6 h-6"
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={2}
              d="M8 10h.01M12 10h.01M16 10h.01M9 16H5a2 2 0 01-2-2V6a2 2 0 012-2h14a2 2 0 012 2v8a2 2 0 01-2 2h-5l-5 5v-5z"
            />
          </svg>
        )}
      </button>

      {/* Chatbot Window */}
      {isOpen && (
        <div className="fixed bottom-24 right-6 z-50 w-96 max-w-[calc(100vw-3rem)] h-[600px] max-h-[calc(100dvh-7.5rem)] panel flex flex-col shadow-2xl">
          {/* Header */}
          <div className="flex items-center justify-between p-4 border-b border-[var(--border-clr)]">
            <div className="flex items-center gap-2">
              <div className="w-8 h-8 rounded-full bg-[var(--accent-clr)] flex items-center justify-center">
                <svg
                  className="w-5 h-5 text-white"
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={2}
                    d="M8 10h.01M12 10h.01M16 10h.01M9 16H5a2 2 0 01-2-2V6a2 2 0 012-2h14a2 2 0 012 2v8a2 2 0 01-2 2h-5l-5 5v-5z"
                  />
                </svg>
              </div>
              <div>
                <h3 className="text-sm font-semibold text-[var(--text-clr)]">
                  F1 Expert
                </h3>
                <p className="text-xs text-[var(--subtext-clr)]">
                  Ask me anything about Formula 1
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={clearChat}
                className="p-1.5 hover:bg-[var(--surface-bg)] rounded transition-colors"
                aria-label="Clear chat"
                title="Clear chat"
              >
                <svg
                  className="w-4 h-4 text-[var(--subtext-clr)]"
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={2}
                    d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"
                  />
                </svg>
              </button>
              <button
                onClick={() => setIsOpen(false)}
                className="p-1.5 hover:bg-[var(--surface-bg)] rounded transition-colors"
                aria-label="Close chatbot"
              >
                <svg
                  className="w-4 h-4 text-[var(--subtext-clr)]"
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={2}
                    d="M6 18L18 6M6 6l12 12"
                  />
                </svg>
              </button>
            </div>
          </div>

          {/* Messages */}
          <div className="flex-1 overflow-y-auto p-4 space-y-4">
            {messages.length === 0 && (
              <div className="text-center text-[var(--subtext-clr)] text-sm py-8">
                <p className="mb-2">Ask about any car, driver, race or corner since 2024.</p>
                <p className="mb-4">Try asking me:</p>
                <div className="space-y-2 text-left">
                  {STARTERS.map((starter) => (
                    <button
                      key={starter}
                      onClick={() => handleSuggestionClick(starter)}
                      className="block w-full text-left p-2 rounded hover:bg-[var(--surface-bg)] text-xs text-[var(--accent-clr)] transition-colors"
                    >
                      {starter}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.map((message, index) => (
              <div
                key={index}
                className={`flex ${message.role === 'user' ? 'justify-end' : 'justify-start'}`}
              >
                <div
                  className={`max-w-[80%] rounded-lg px-3 py-2 ${
                    message.role === 'user'
                      ? 'bg-[var(--accent-clr)] text-white'
                      : 'bg-[var(--surface-bg)] text-[var(--text-clr)] border border-[var(--border-clr)]'
                  }`}
                >
                  {message.role === 'user' ? (
                    <p className="text-sm whitespace-pre-wrap">{message.content}</p>
                  ) : (
                    <MarkdownMessage content={message.content} />
                  )}
                </div>
              </div>
            ))}

            {loading && (
              <div className="flex justify-start">
                <div className="bg-[var(--surface-bg)] rounded-lg px-3 py-2 border border-[var(--border-clr)]">
                  <div className="flex items-center gap-2">
                    <div className="w-2 h-2 bg-[var(--accent-clr)] rounded-full animate-bounce"></div>
                    <div className="w-2 h-2 bg-[var(--accent-clr)] rounded-full animate-bounce" style={{ animationDelay: '0.2s' }}></div>
                    <div className="w-2 h-2 bg-[var(--accent-clr)] rounded-full animate-bounce" style={{ animationDelay: '0.4s' }}></div>
                  </div>
                </div>
              </div>
            )}

            <div ref={messagesEndRef} />
          </div>

          {/* Input */}
          <div className="p-4 border-t border-[var(--border-clr)]">
            <form onSubmit={handleSubmit} className="flex gap-2">
              <input
                ref={inputRef}
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="Ask about F1..."
                className="flex-1 input-slim text-sm"
                maxLength={600}
                disabled={loading}
              />
              <button
                type="submit"
                disabled={loading || !input.trim()}
                className="px-4 py-2 bg-[var(--accent-clr)] text-white rounded-lg hover:opacity-90 disabled:opacity-50 disabled:cursor-not-allowed transition-opacity"
              >
                <svg
                  className="w-5 h-5"
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={2}
                    d="M12 19l9 2-9-18-9 18 9-2zm0 0v-8"
                  />
                </svg>
              </button>
            </form>
            {!loading && followUps.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-2">
                {followUps.map((suggestion) => (
                  <button
                    key={suggestion}
                    onClick={() => handleSuggestionClick(suggestion)}
                    className="text-left text-xs px-2 py-1 rounded bg-[var(--surface-bg)] text-[var(--accent-clr)] hover:bg-[var(--border-clr)] transition-colors"
                  >
                    {suggestion}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </>
  )
}

