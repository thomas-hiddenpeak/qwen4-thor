import type { Response, ResponseCreateParamsNonStreaming } from 'openai/resources/responses/responses';
import { responseMcpDecisions, verifiedResponseToolSubmission } from '../new/tools/serve_responses/stream_client.mjs';

declare const resource: Response;
declare const proposal: Extract<Response['output'][number],{type:'mcp_approval_request'}>;
const options = {request:{input:'read'},responseId:'resp_initial'};
const review = {proposal,approve:false,reason:'out of scope'};
const mcpDecisions = [review];
const {input} = responseMcpDecisions(resource,mcpDecisions,options);
const body = {model:'m',previous_response_id:options.responseId,input};
const saved: ResponseCreateParamsNonStreaming = verifiedResponseToolSubmission(
  resource,new Map(),body,{...options,mcpDecisions});
const mixed = {...body,input:[...input,{type:'function_call_output',call_id:'c',output:'794'}]};
const copy: typeof mixed = verifiedResponseToolSubmission(
  resource,new Map([['c','794']]),mixed,{...options,mcpDecisions});
// @ts-expect-error A decision requires an actual boolean.
verifiedResponseToolSubmission(resource,new Map(),body,{...options,mcpDecisions:[{proposal,approve:0}]});
// @ts-expect-error An append is not an approval continuation.
verifiedResponseToolSubmission(resource,new Map(),{items:input},{...options,conversationId:'c',mcpDecisions});
// @ts-expect-error A local prior proposal cannot replace an approval record.
verifiedResponseToolSubmission(resource,new Map(),mixed,{...options,mcpDecisions:[proposal]});
