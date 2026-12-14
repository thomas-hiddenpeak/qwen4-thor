import { readResponseResource, readResponseTerminal, type ResponseReadOptions } from '../../../tools/serve_responses/stream_client.mjs';

const input = { id: 'resp_test', status: 'completed', output: [], top_logprobs: 2 };
const opts = { request: { stream: true, top_logprobs: 2 }, retrievalInclude: ['message.output_text.logprobs'] } as const;
const checked: ResponseReadOptions = opts;
const count: number = readResponseResource(input, opts).top_logprobs;
const result = await readResponseTerminal([{ type: 'response.completed', response: input }],
  { ...checked, retrievalInclude: [], retrieveStored: () => input });
const output: never[] = result.output;
// @ts-expect-error The retrieval selection must be an array.
readResponseResource(input, { retrievalInclude: 'message.output_text.logprobs' });
// @ts-expect-error Selector values cannot be booleans.
readResponseTerminal([], { retrievalInclude: [true] });
