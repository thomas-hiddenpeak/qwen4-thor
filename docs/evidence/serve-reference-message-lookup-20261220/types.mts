import { recoverStoredWrite, type StoredMessageItem } from './tools/serve_responses/stream_client.mjs';

declare const client: Parameters<typeof recoverStoredWrite>[0];
const message = { type: 'message', id: 'm1', status: 'completed', role: 'assistant',
  phase: 'final_answer', content: [{ type: 'output_text', text: 'v1', annotations: [], logprobs: [] }] } as const;
const originals: readonly StoredMessageItem[] = [
  message, { ...message, id: 'm2', phase: null, role: 'user',
    content: [{ type: 'input_text', text: 'version' },
      { type: 'input_image', detail: 'auto', image_url: null },
      { type: 'input_file', file_id: 'f' }] },
];
await recoverStoredWrite(client, '/v1/conversations/conv_a/items',
  { items: [{ id: 'm1' }, { id: 'm2', type: null }] },
  { key: 'lookup', capabilities: {}, storedMessageItems: originals });
// @ts-expect-error A public message requires the original status.
const partial: StoredMessageItem = { type: 'message', id: 'm1', role: 'assistant', content: [] };
// @ts-expect-error An item reference is not the message.
const ref: StoredMessageItem = { type: 'item_reference', id: 'm1' };
// @ts-expect-error A projected output still has a scores array.
const missing: StoredMessageItem = { ...message, content: [{ type: 'output_text', text: 'ok', annotations: [] }] };
// @ts-expect-error The source must be saved JSON.
const bad: StoredMessageItem = { ...message, content: [{ ...message.content[0], annotations: [() => 'file'] }] };
