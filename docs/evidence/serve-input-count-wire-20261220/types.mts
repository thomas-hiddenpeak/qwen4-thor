import type OpenAI from 'openai';
import {readCompactWindow} from './stream_client.mjs';
import {singleWriteClient} from './write_client.mjs';

export async function continueCompact(client: OpenAI, model: string,
    history: Parameters<OpenAI['responses']['compact']>[0]['input'], beta = false) {
  const body = {model, input: history};
  const once = singleWriteClient(client);
  const pending = beta
    ? once.post('/responses/compact?beta=true', {body})
    : once.responses.compact(body);
  const window = await readCompactWindow(pending);
  const ids: string[] = [];
  for (const item of window.output) {
    if (item.type === 'message' && item.role === 'user') ids.push(item.id);
  }
  const answer = await singleWriteClient(client).post('/responses', {
    body: {model, input: window.output, store: false},
  });
  return {ids, answer};
}

import {countResponseInputTokens} from './write_client.mjs';

type Body = NonNullable<Parameters<OpenAI['responses']['inputTokens']['count']>[0]>;
export function typedCount(client: OpenAI, body: Body, signal: AbortSignal): Promise<number> {
  return countResponseInputTokens(client, body, {beta: true, signal});
}

function invalid(client: OpenAI) {
  // @ts-expect-error beta must be a boolean
  countResponseInputTokens(client, {}, {beta: 'false'});
  // @ts-expect-error pass an object, not an array of messages
  countResponseInputTokens(client, []);
}
