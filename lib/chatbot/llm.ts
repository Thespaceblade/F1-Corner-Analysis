/**
 * Chat model client for the chatbot, backed by Azure OpenAI.
 *
 * Auth is keyless: DefaultAzureCredential uses the Container App's managed
 * identity in Azure and your `az login` session locally. Both need the
 * "Cognitive Services OpenAI User" role on the Azure OpenAI resource.
 */

import { AzureOpenAI } from 'openai'
import { DefaultAzureCredential, getBearerTokenProvider } from '@azure/identity'
import type {
  ChatCompletionMessage,
  ChatCompletionMessageParam,
  ChatCompletionTool,
} from 'openai/resources/chat/completions'

const API_VERSION = '2024-10-21'

let client: AzureOpenAI | null = null

export function isLlmConfigured(): boolean {
  return !!process.env.AZURE_OPENAI_ENDPOINT && !!process.env.AZURE_OPENAI_DEPLOYMENT
}

function getClient(): AzureOpenAI {
  if (client) return client
  const credential = new DefaultAzureCredential()
  client = new AzureOpenAI({
    endpoint: process.env.AZURE_OPENAI_ENDPOINT,
    deployment: process.env.AZURE_OPENAI_DEPLOYMENT,
    apiVersion: API_VERSION,
    azureADTokenProvider: getBearerTokenProvider(credential, 'https://cognitiveservices.azure.com/.default'),
    // The SDK waits as long as a rate limit response asks before it retries.
    maxRetries: 2,
    timeout: 30_000,
  })
  return client
}

export type CompleteChat = (
  messages: ChatCompletionMessageParam[],
  tools: ChatCompletionTool[],
  allowTools: boolean,
) => Promise<ChatCompletionMessage>

/** One model turn: either tool calls to run or text. Pass no tools for text only. */
export const completeChat: CompleteChat = async (messages, tools, allowTools) => {
  const response = await getClient().chat.completions.create({
    model: process.env.AZURE_OPENAI_DEPLOYMENT as string,
    messages,
    ...(tools.length ? { tools, tool_choice: allowTools ? ('auto' as const) : ('none' as const) } : {}),
    temperature: 0.2,
    max_tokens: 700,
  })
  const message = response.choices[0]?.message
  if (!message) throw new Error('The model returned no message')
  return message
}
