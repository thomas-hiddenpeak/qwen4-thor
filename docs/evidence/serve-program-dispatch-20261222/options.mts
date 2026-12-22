import type { ResponseReadOptions, ResponseToolOutputOptions } from '../../../tools/serve_responses/stream_client.mjs';
const proof = { request:{ input:'query', tools:[] }, response_id:'original', response:{id:'original'} };
const before = { previous_response_id:'first', items:[] };
const options = {
  responseId:'next', request:{ previous_response_id:'first' },
  toolHistory:{ inherited:before, program_dispatches:[{...proof, tool_history:{inherited:before}}] },
} satisfies ResponseReadOptions;
const use:ResponseToolOutputOptions = options;
type Proof = NonNullable<NonNullable<ResponseReadOptions['toolHistory']>['program_dispatches']>[number];
// @ts-expect-error Require a separately retained response ID.
const missing:Proof = {request:{}, response:{}};
// @ts-expect-error Never recursively accept local dispatches.
const nested:Proof = {...proof, tool_history:{program_dispatches:[proof]}};
