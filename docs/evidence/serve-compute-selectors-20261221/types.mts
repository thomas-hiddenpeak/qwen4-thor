import type OpenAI from 'openai';
import {compactWindow} from './compact_client.mjs';
import {countResponseInputTokens} from './write_client.mjs';

export async function checkBudget(client: OpenAI, model: string, input: object[],
    beta: boolean, multiAgent: boolean, budget: number, signal?: AbortSignal) {
  const body = {model, input};
  const options = {beta, multiAgent, signal};
  const tokens = await countResponseInputTokens(client, body, options);
  if (tokens <= budget) return {tokens, input};
  const window = await compactWindow(client, body, options);
  return {tokens, input: window.output};
}

declare const client: OpenAI;
const tokens: Promise<number> = countResponseInputTokens(client, {}, {beta:false, multiAgent:true});
const compact: Promise<import('./stream_client.mjs').CompactWindow> =
  compactWindow(client, {model:'m'}, {beta:true});
// @ts-expect-error Node uses multiAgent
countResponseInputTokens(client, {}, {multi_agent:true});
// @ts-expect-error use booleans
compactWindow(client, {model:'m'}, {multiAgent:1});
// @ts-expect-error retries are not configurable
compactWindow(client, {model:'m'}, {maxRetries:1});
// @ts-expect-error the request must be a JSON object
compactWindow(client, []);
