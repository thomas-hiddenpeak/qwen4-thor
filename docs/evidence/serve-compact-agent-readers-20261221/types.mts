import type OpenAI from 'openai';
import {compactWindow} from './compact_client.mjs';
import {inspectCompactArchive, readCompactWindow} from './stream_client.mjs';

export async function checkedWindow(client: OpenAI, input: object[], model: string) {
  const window = await compactWindow(client, {input, model}, {multiAgent:true});
  for (const item of window.output) {
    if (item.type === 'multi_agent_call') {
      const args: string = item.arguments;
      const action: string = item.action;
      const sender: string | undefined = item.agent?.agent_name;
      // @ts-expect-error input calls have no status
      item.status;
    }
    if (item.type === 'multi_agent_call_output') {
      const key: string = item.call_id;
      for (const part of item.output) {
        const text: string = part.text;
        for (const ref of part.annotations ?? []) {
          if (ref.type === 'file_citation') {
            const index: number = ref.index;
          } else {
            const end: number = ref.end_index;
          }
        }
        // @ts-expect-error result text is not assistant output
        part.logprobs;
      }
    }
    if (item.type === 'message' && item.role === 'assistant') {
      const child: string | undefined = item.agent?.agent_name;
    }
  }
  return window.output;
}

declare const pending: ReturnType<OpenAI['responses']['compact']>;
declare const saved: Response;
readCompactWindow(pending, {multiAgent:true});
inspectCompactArchive(saved, {multiAgent:true});
// @ts-expect-error query selectors never select agent output
readCompactWindow(pending, {beta:true});
// @ts-expect-error retain the original boolean
inspectCompactArchive(saved, {multiAgent:'false'});
