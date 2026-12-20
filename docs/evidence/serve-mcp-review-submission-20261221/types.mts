import type { Response, ResponseCreateParamsNonStreaming } from 'openai/resources/responses/responses';
import { responseMcpDecisions, readResponseResource } from '../new/tools/serve_responses/stream_client.mjs';

declare const resource: Response;
declare const proposal: Extract<Response['output'][number],{type:'mcp_approval_request'}>;
const options = {request:{input:'read'},responseId:'resp_initial'};
const reviewed = {proposal, approve:false, reason:'not permitted'};
const {input, mcpApprovalRequests} = responseMcpDecisions(resource,[reviewed],options);
const request: ResponseCreateParamsNonStreaming = {model:'m',previous_response_id:options.responseId,input};
readResponseResource(resource,{request,mcpApprovalRequests});
// @ts-expect-error A decision is required.
responseMcpDecisions(resource,[{proposal}],options);
// @ts-expect-error No truthy coercion.
responseMcpDecisions(resource,[{proposal,approve:'false'}],options);
// @ts-expect-error A bare ID does not identify the operation the user saw.
responseMcpDecisions(resource,[{proposal:{id:'id'},approve:false}],options);
// @ts-expect-error The original response ID is required.
responseMcpDecisions(resource,[reviewed],{request:options.request});
