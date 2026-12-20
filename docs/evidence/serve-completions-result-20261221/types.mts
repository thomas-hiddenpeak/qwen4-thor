import type OpenAI from 'openai';
import {createCompletion} from '../client/client.mjs';

export async function complete(client: OpenAI, model: string, signal: AbortSignal) {
  const result = await createCompletion(client, {
    model, prompt: ['A', 'B'], n: 2, stream: true, stream_options: {include_usage: true},
  }, {signal});
  // @ts-expect-error the usage frame is optional for streaming requests
  const count = result.usage.total_tokens;
  return result.choices.map(c => [c.index, c.text, c.finish_reason, c.logprobs?.tokens, count]);
}
