import { responseClientCalls } from '../../../tools/serve_responses/stream_client.mjs';
type Item = { type: 'function_call'; arguments: string } | { type: 'custom_tool_call'; input: string }
          | { type: 'function_call_output'; output: string } | { type: 'message'; content: unknown[] };
declare const resource: { id: string; status: string; output: Item[] };
for (const item of responseClientCalls(resource, { request: { session: 's' } })) {
  const text: string = item.type === 'function_call' ? item.arguments : item.input;
  // @ts-expect-error A hosted result is never returned here.
  item.output;
}
