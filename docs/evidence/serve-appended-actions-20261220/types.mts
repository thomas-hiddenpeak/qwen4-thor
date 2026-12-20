import { recoverStoredWrite, type StoredToolItem } from './tools/serve_responses/stream_client.mjs';

declare const sdk: Parameters<typeof recoverStoredWrite>[0];
const shell = { type: 'shell_call', id: 'a', call_id: 'c', status: 'completed',
  environment: { type: 'container_reference', container_id: 'box' },
  action: { commands: ['example'], max_output_length: null, timeout_ms: 10 } } as const;
const row = { stdout: 'ok', stderr: '', outcome: { type: 'exit', exit_code: 0 } } as const;
const result = { type: 'shell_call_output', id: 'b', call_id: 'c', status: 'completed',
  max_output_length: null, output: [row] } as const;
const patch = { type: 'apply_patch_call', id: 'p', call_id: 'q', status: 'completed',
  operation: { type: 'update_file', path: 'a', diff: 'change' } } as const;
const local = { type: 'local_shell_call', id: 'l', call_id: 'local', status: 'completed',
  action: { type: 'exec', env: { PROJECT: 'docs' }, command: ['example'], user: null } } as const;
const original: readonly StoredToolItem[] = [shell, result, patch, local,
  { type: 'apply_patch_call_output', id: 'd', call_id: 'q', status: 'failed', output: null },
  { type: 'local_shell_call_output', id: 'm', call_id: 'local', status: null, output: 'ok' },
  { type: 'custom_tool_call', id: 'r', call_id: 'read', name: 'docs', input: 'release' },
];
recoverStoredWrite(sdk, '/v1/conversations/conv_example/items', { items: original.map(({ id }) => ({ id })) },
  { key: 'sample', capabilities: {}, storedToolItems: original });

// @ts-expect-error Stored shell command defaults are present even if the request omitted them.
const incompleteAction: StoredToolItem = { ...shell, action: { commands: [] } };
// @ts-expect-error An exit result carries a numeric status.
const wrongResult: StoredToolItem = { ...result, output: [{ ...row, outcome: { type: 'exit', exit_code: false } }] };
// @ts-expect-error A create operation requires the diff.
const wrongPatch: StoredToolItem = { ...patch, operation: { type: 'create_file', path: 'file' } };
// @ts-expect-error A local command environment is a string map.
const wrongLocal: StoredToolItem = { ...local, action: { ...local.action, env: { key: 1 } } };
// @ts-expect-error The public local result has a resolved target.
const missingTarget: StoredToolItem = { type: 'local_shell_call_output', id: 'id', output: 'ok' };
