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
      for (const part of item.content) {
        if (part.type !== 'output_text') continue;
        for (const ref of part.annotations) {
          if (ref.type === 'file_path') {
            const file: string = ref.file_id;
          }
        }
        const score: number | undefined = part.logprobs?.[0]?.top_logprobs[0]?.logprob;
      }
      if (item.agent !== undefined) {
        const type: 'output_text' | 'refusal' = item.content[0].type;
      }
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

import type {CompactWindowItem} from './stream_client.mjs';
const assistant = {type:'message', role:'assistant', id:'m', status:'completed'} as const;
const agent = {agent_name:'root/reader'};
const prompt = [{type:'input_text' as const, text:'37'}];
const input: CompactWindowItem = {...assistant, content:prompt};
const answer: CompactWindowItem = {...assistant, agent, content:[{type:'output_text', text:'37', annotations:[]}]};
// @ts-expect-error an agent-attributed message only contains assistant output
const invalid: CompactWindowItem = {...assistant, agent, content:prompt};
// @ts-expect-error explicit null still selects the submitted agent message shape
const invalidNull: CompactWindowItem = {...assistant, agent:null, content:prompt};
// @ts-expect-error retained assistant output_text requires annotations
const noRefs: CompactWindowItem = {...assistant, agent, content:[{type:'output_text', text:'37'}]};
