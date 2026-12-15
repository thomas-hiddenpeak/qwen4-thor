import {responseStructuredText, readResponseResource} from './client/tools/serve_responses/stream_client.mjs';
const response = { id: 'resp_test', status: 'completed', output: [] };
const request = { text: { format: { type: 'json_object' } } };
const resource: typeof response = readResponseResource(response, {request});
const answer: string | null = responseStructuredText(resource, {request, retrievalInclude: []});
// @ts-expect-error require original request
responseStructuredText(response, {});
// @ts-expect-error check non-answer turns before parsing
JSON.parse(answer);
