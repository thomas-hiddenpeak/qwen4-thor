import { recoverStoredWrite, type StoredFunctionResult } from './tools/serve_responses/stream_client.mjs';

declare const sdk: Parameters<typeof recoverStoredWrite>[0];
const target = '/v1/conversations/conv_fixture/items';
const body = { items: [{ id: 'result' }] };
const opts = { key: 'sample', capabilities: {} };
const item = { type: 'function_call_output', id: 'result', call_id: 'tool',
  status: 'completed', output: [{ type: 'input_text', text: 'ok' }] } as const;
const originals: readonly StoredFunctionResult[] = [item];
recoverStoredWrite(sdk, target, body, opts);
recoverStoredWrite(sdk, target, body, { ...opts, storedOutputs: originals });
recoverStoredWrite(sdk, target, body, { ...opts, storedOutputs: [{ ...item, output: 'ok' }] });
// @ts-expect-error The retained original has a concrete target.
recoverStoredWrite(sdk, target, body, { ...opts, storedOutputs: [{ ...item, call_id: null }] });
// @ts-expect-error An ID reference alone is not an original result.
recoverStoredWrite(sdk, target, body, { ...opts, storedOutputs: [{ id: 'result' }] });
