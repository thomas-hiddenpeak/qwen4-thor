import { recoverStoredWrite, type StoredToolItem } from './tools/serve_responses/stream_client.mjs';

declare const sdk: Parameters<typeof recoverStoredWrite>[0];
const child = { type: 'function', name: 'search', parameters: { type: 'object' }, strict: null } as const;
const declaration = { type: 'additional_tools', id: 'a', role: 'developer', tools: [child] } as const;
const call = { type: 'tool_search_call', id: 's', call_id: null, execution: 'server',
  status: 'in_progress', arguments: { paths: ['project'] } } as const;
const result = { type: 'tool_search_output', id: 'r', call_id: 'query', execution: 'client',
  status: 'completed', tools: [{ type: 'namespace', name: 'project', description: 'docs', tools: [child] }] } as const;
const original: readonly StoredToolItem[] = [declaration, call, result, { ...call, id: 'c', arguments: null },
  { ...call, id: 'x', arguments: [7, true, { name: 'doc' }] }];
recoverStoredWrite(sdk, '/v1/conversations/conv_example/items', { items: original.map(({ id }) => ({ id })) },
  { key: 'sample', capabilities: {}, storedToolItems: original });

// @ts-expect-error Stored search calls must retain arguments.
const missing: StoredToolItem = { type: 'tool_search_call', id: 's', call_id: null, execution: 'server', status: 'completed' };
// @ts-expect-error A nested function cannot be retained as JSON.
const invalid: StoredToolItem = { ...call, arguments: { paths: [() => 'name'] } };
// @ts-expect-error Stored search outputs require a concrete execution mode.
const wrong: StoredToolItem = { ...result, execution: null };
// @ts-expect-error Each visible declaration has a type.
const empty: StoredToolItem = { ...declaration, tools: [{}] };
