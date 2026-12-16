import { readResponseResource, readResponseTerminal, responseClientCalls, responseStructuredText,
  type ResponseReadOptions } from '../../../tools/serve_responses/stream_client.mjs';
const request = { input: [{ id: 'tools' }] };
const local = { referenced_items: [{ id:'tools', type:'additional_tools', tools:[] }] } as const;
const options = { request, toolHistory: local };
const reply = { id:'r', status:'completed', output: [{type:'function_call'}] };
readResponseResource(reply, options);
responseStructuredText(reply, options);
responseClientCalls(reply, options);
void readResponseTerminal([], { request, toolHistory: {sealed_prefix: { encrypted_content:'s', items:[] }} });
const invalid: ResponseReadOptions = {
  // @ts-expect-error A receipt without an item ID cannot resolve a stored reference.
  toolHistory: { referenced_items: [{type:'additional_tools'}] },
};
