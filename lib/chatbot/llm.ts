/**
 * Chat completion client for the chatbot, backed by Azure OpenAI.
 *
 * Auth is keyless: DefaultAzureCredential uses the Container App's managed
 * identity in Azure and your `az login` session locally. Both need the
 * "Cognitive Services OpenAI User" role on the Azure OpenAI resource.
 */

import { AzureOpenAI } from 'openai'
import { DefaultAzureCredential, getBearerTokenProvider } from '@azure/identity'

const API_VERSION = '2024-10-21'

let client: AzureOpenAI | null = null

export function isLlmConfigured(): boolean {
  return !!process.env.AZURE_OPENAI_ENDPOINT && !!process.env.AZURE_OPENAI_DEPLOYMENT
}

function getClient(): AzureOpenAI {
  if (client) return client
  if (!isLlmConfigured()) {
    throw new Error('AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_DEPLOYMENT must be set')
  }
  const credential = new DefaultAzureCredential()
  client = new AzureOpenAI({
    endpoint: process.env.AZURE_OPENAI_ENDPOINT,
    deployment: process.env.AZURE_OPENAI_DEPLOYMENT,
    apiVersion: API_VERSION,
    azureADTokenProvider: getBearerTokenProvider(
      credential,
      'https://cognitiveservices.azure.com/.default'
    ),
  })
  return client
}

/** Sends one prompt and returns the model's text reply. */
export async function completePrompt(prompt: string): Promise<string> {
  const response = await getClient().chat.completions.create({
    model: process.env.AZURE_OPENAI_DEPLOYMENT as string,
    messages: [{ role: 'user', content: prompt }],
    temperature: 0,
    max_tokens: 800,
  })
  return response.choices[0]?.message?.content ?? ''
}
