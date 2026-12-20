import type { Response, ResponseInput } from 'openai/resources/responses/responses';
import {responseToolOutputs, type ResponseToolResultPart} from '../new/tools/serve_responses/stream_client.mjs';

declare const data: Response;
const request = {input:'read', tools:[{type:'function', name:'read', output_schema:{type:'integer'}}]};
const options = {request, responseId:'resp_report'};
const parts: ResponseToolResultPart[] = [
  {type:'input_text',text:'release notes'},
  {type:'input_image',file_id:'file_img',detail:'auto'},
  {type:'input_file',file_id:'file_video',detail:'low'},
];
const values = new Map<string,string | ResponseToolResultPart[]>([['one','794'],['two',parts]]);
const input: ResponseInput = responseToolOutputs(data, values, options);
const after: ResponseInput = responseToolOutputs(data, new Map([['two',parts]]),
  {...options, confirmedCallIds:['one']});
const prior: ResponseInput = responseToolOutputs(data, values,
  {...options, toolHistory:{inherited:{conversation:'conv_1',items:[]}}});
// @ts-expect-error The inherited prefix must name one owner.
responseToolOutputs(data, values, {...options, toolHistory:{inherited:{items:[]}}});
// @ts-expect-error Require a saved response ID.
responseToolOutputs(data, values, {request});
// @ts-expect-error Require the original request.
responseToolOutputs(data, values, {responseId:data.id});
// @ts-expect-error A JSON result must retain its original text.
responseToolOutputs(data, new Map([['one',794]]), options);
// @ts-expect-error A server's prepared media is not new input.
const frames: ResponseToolResultPart = {type:'input_video_frames'};
