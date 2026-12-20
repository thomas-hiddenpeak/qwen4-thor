import type OpenAI from 'openai';
import {readCompactWindow} from './stream_client.mjs';

export async function continueCompact(client: OpenAI, model: string,
    history: Parameters<OpenAI['responses']['compact']>[0]['input'], beta = false) {
  const body = {model, input: history};
  const options = {maxRetries: 0, fetchOptions: {redirect: 'error' as const}};
  const pending = beta
    ? client.post('/responses/compact?beta=true', {...options, body})
    : client.responses.compact(body, options);
  const window = await readCompactWindow(pending);
  const ids: string[] = [];
  for (const item of window.output) {
    if (item.type === 'message' && item.role === 'user') ids.push(item.id);
  }
  const answer = await client.post('/responses', {
    ...options, body: {model, input: window.output, store: false},
  });
  return {ids, answer};
}
import type {CompactWindowItem} from './stream_client.mjs';

export function inspect(item: CompactWindowItem) {
  const id: string = item.id;
  if (item.type === 'message' && item.role === 'user') {
    for (const part of item.content) {
      if (part.type === 'input_text') part.text.toUpperCase();
      if (part.type === 'input_file') part.file_id?.trim();
      // @ts-expect-error generated text is not retained user input
      if (part.type === 'output_text') throw new Error();
    }
  }
  if (item.type === 'custom_tool_call') {
    item.input.toLowerCase();
    // @ts-expect-error custom calls do not carry function arguments
    item.arguments;
  }
  if (item.type === 'function_call_output' && Array.isArray(item.output)) {
    for (const part of item.output) {
      if (part.type === 'input_image') part.detail.toUpperCase();
    }
  }
  if (item.type === 'program') item.fingerprint.toLowerCase();
  if (item.type === 'local_shell_call_output') item.output.trim();
  if (item.type === 'tool_search_output') void item.tools.length;
  if (item.type === 'compaction') item.encrypted_content.trim();
  return id;
}

export function imagePolicy(window: Awaited<ReturnType<typeof readCompactWindow>>) {
  const policy: 'enabled' | 'disabled' | undefined = window.image?.context_compression;
  return policy;
}
