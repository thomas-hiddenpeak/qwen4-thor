import type { Response } from 'openai/resources/responses/responses';
import { verifiedResponseToolSubmission, responseToolOutputs } from '../new/tools/serve_responses/stream_client.mjs';

declare const resource: Response;
const options = {request:{input:'read'},responseId:'resp_initial'};
const values = new Map([['c','794']]);
const input = responseToolOutputs(resource,values,options);
const answer = {previous_response_id:options.responseId,model:'m',input};
const checked: typeof answer = verifiedResponseToolSubmission(resource,values,answer,options);
const append = {items:input};
const saved: typeof append = verifiedResponseToolSubmission(resource,values,append,
  {...options,conversationId:'conv_1'});
// @ts-expect-error Appends require the original destination.
verifiedResponseToolSubmission(resource,values,append,options);
// @ts-expect-error A response follow-up has its own parent ID in the body.
verifiedResponseToolSubmission(resource,values,answer,{...options,conversationId:'conv_1'});
// @ts-expect-error The original response ID is required.
verifiedResponseToolSubmission(resource,values,answer,{request:options.request});
// @ts-expect-error Raw tool text must not turn into a number.
verifiedResponseToolSubmission(resource,new Map([['c',794]]),answer,options);
// @ts-expect-error A text-only prompt lacks a batch of saved results.
verifiedResponseToolSubmission(resource,values,{input:'go'},options);
