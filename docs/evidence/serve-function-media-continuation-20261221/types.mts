import type {Response, ResponseInput} from 'openai/resources/responses/responses';
import {responseToolOutputs, verifiedResponseToolSubmission, type ResponseToolResultPart,
        type ResponseAppendResultPart} from '../new/tools/serve_responses/stream_client.mjs';

declare const resource: Response;
const options = {request:{input:'go'}, responseId:'resp_test'};
const nullable: ResponseToolResultPart[] = [
  {type:'input_image', image_url:'https://example.invalid/p'},
  {type:'input_file', file_data:'YQ==', file_url:null, filename:null, prompt_cache_breakpoint:null},
  {type:'input_text', text:'a', prompt_cache_breakpoint:{mode:'explicit'}},
];
const values = new Map([['c',nullable]]);
const items = responseToolOutputs(resource, values, options);
const input: ResponseInput = items;
const submit = verifiedResponseToolSubmission(resource, values,
  {input,previous_response_id:options.responseId}, options);
const append = {...options,conversationId:'conv_a'};
const strict: ResponseAppendResultPart[] = [{type:'input_image', file_id:'f', detail:'auto'}];
const safe = new Map([['c',strict]]);
const direct = responseToolOutputs(resource, safe, append);
const output: string | ResponseAppendResultPart[] = direct[0].output;
verifiedResponseToolSubmission(resource, safe, {items:direct}, append);
for (const row of items) {
  if (row.type === 'custom_tool_call_output') {
    const checked: string | ResponseAppendResultPart[] = row.output;
  }
}
// @ts-expect-error Direct appends cannot carry the wider function result shape.
responseToolOutputs(resource, values, append);
// @ts-expect-error Receipt checks on the append route use the same narrower map.
verifiedResponseToolSubmission(resource, values, {items}, append);
// @ts-expect-error An explicit null detail is invalid for an image.
const bad: ResponseToolResultPart = {type:'input_image',file_id:'f',detail:null};
// @ts-expect-error Custom tool images require a detail.
const noDetail: ResponseAppendResultPart = {type:'input_image',file_id:'f'};
