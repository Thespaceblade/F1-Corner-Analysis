/** Request and response types for the chatbot API. */

export type ChatMessage = {
  role: 'user' | 'assistant'
  content: string
}

/** What the visitor has open, used when a question leaves the race or year out. */
export type PageContext = {
  track?: string
  year?: number
  session?: string
  drivers?: string[]
}

export type ChatRequest = {
  query: string
  history?: ChatMessage[]
  page?: PageContext
}

export type ChatResponse = {
  answer: string
  /** Data looked up to answer, such as "Car comparison 2026". Empty for general F1 knowledge. */
  sources: string[]
  followUpSuggestions: string[]
}

export type ChatError = {
  error: string
  message: string
}
