import type { Response } from 'openai/resources/responses/responses';
import { verifiedResponseToolSubmission, type ResponseSubmissionTargets }
  from '../new/tools/serve_responses/stream_client.mjs';

declare const source: Response;
const values = new Map([['n','794']]);
const body = {previous_response_id:'resp_id',input:[{type:'function_call_output',output:'794'}]} as const;
const submissionTargets = {call_ids:['n']} as const satisfies ResponseSubmissionTargets;
const options = {request:{input:'read'},responseId:'resp_id',submissionTargets};
const checked: typeof body = verifiedResponseToolSubmission(source,values,body,options);
const append = {items:body.input};
const saved: typeof append = verifiedResponseToolSubmission(source,values,append,{
  ...options,conversationId:'conv',submissionTargets:{...submissionTargets,resolved_items:[{id:'it'}]}
});
// @ts-expect-error A known local target does not add a field to the submitted item.
checked.input[0].call_id;
// @ts-expect-error An append needs its own conversation ID.
verifiedResponseToolSubmission(source,values,append,options);
// @ts-expect-error The caller must retain the original targets separately from stored items.
verifiedResponseToolSubmission(source,values,body,{...options,submissionTargets:{stored_items:[]}});
// @ts-expect-error A call identifier cannot be a numeric index.
verifiedResponseToolSubmission(source,values,body,{...options,submissionTargets:{call_ids:[0]}});
