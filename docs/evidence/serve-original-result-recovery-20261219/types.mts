import { recoverStoredWrite, type StoredToolItem } from './tools/serve_responses/stream_client.mjs';

declare const sdk: Parameters<typeof recoverStoredWrite>[0];
const target = '/v1/conversations/conv_fixture/items';
const body = { items: [{ id: 'result' }] };
const opts = { key: 'sample', capabilities: {} };
const item = { type: 'function_call_output', id: 'result', call_id: 'tool',
  status: 'completed', output: [{ type: 'input_text', text: 'ok' }] } as const;
const originals: readonly StoredToolItem[] = [item];
recoverStoredWrite(sdk, target, body, opts);
recoverStoredWrite(sdk, target, body, { ...opts, storedToolItems: originals });
recoverStoredWrite(sdk, target, body, { ...opts, storedToolItems: [{ ...item, output: 'ok' }] });
// @ts-expect-error The retained original has a concrete target.
recoverStoredWrite(sdk, target, body, { ...opts, storedToolItems: [{ ...item, call_id: null }] });
// @ts-expect-error An ID reference alone is not an original result.
recoverStoredWrite(sdk, target, body, { ...opts, storedToolItems: [{ id: 'result' }] });
const tools: readonly StoredToolItem[] = [
  { type: 'mcp_approval_request', id: 'ask', name: 'read', arguments: '{}', server_label: 'project' },
  { type: 'mcp_approval_response', id: 'answer', approve: false, approval_request_id: 'ask', request_id: 'ask' },
  { type: 'custom_tool_call', id: 'op', call_id: 'query', name: 'read', input: 'version' },
  { type: 'custom_tool_call_output', id: 'data', call_id: 'query', output: '794' },
  { type: 'function_call', id: 'call', call_id: 'tool', name: 'read', arguments: '{}', status: 'completed' },
  item,
];
recoverStoredWrite(sdk, target, { items: tools.map(({ id }) => ({ id })) }, { ...opts, storedToolItems: tools });
// @ts-expect-error The stored approval decision must be a boolean.
const wrong: StoredToolItem = { type: 'mcp_approval_response', id: 'a', approve: 1, approval_request_id: 'b', request_id: 'b' };
