import type { Response } from 'openai/resources/responses/responses';
import { type ResponseReadOptions, readResponseResource, readResponseTerminal,
  responseClientCalls, responseStructuredText } from './tools/serve_responses/stream_client.mjs';

declare const earlier: Response;
declare const next: Response;
declare const request: object;
const proposals = earlier.output.filter(item => item.type === 'mcp_approval_request');
const options = { request, mcpApprovalRequests: proposals } satisfies ResponseReadOptions;
readResponseResource(next, options);
responseClientCalls(next, options);
responseStructuredText(next, options);
await readResponseTerminal([{ type: 'response.completed', response: next }], options);
// @ts-expect-error A mixed page of output items is not a list of proposals.
readResponseResource(next, { request, mcpApprovalRequests: earlier.output });
// @ts-expect-error Each proposal must have the exact argument string.
readResponseResource(next, { request, mcpApprovalRequests: [{ ...proposals[0], arguments: {} }] });
