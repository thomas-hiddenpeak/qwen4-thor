import type {ResponseReadOptions} from '../../../tools/serve_responses/stream_client.mjs';
import type {ToolFollowupProof} from '../../../tools/serve_responses/tool_input_recovery.mjs';

type History = NonNullable<ResponseReadOptions['toolHistory']>;
type Dispatch = NonNullable<History['program_dispatches']>[number];
const original = {
  request:{prompt:{id:'p'},input:'lookup'},response_id:'resp_original',response:{id:'resp_original'},
  prompt_version:{id:'p',object:'prompt.version',version:'1',definition:{request:{tools:[]}}},
} satisfies Dispatch;
const approval = {type:'mcp_approval_request',id:'ask',name:'read',server_label:'project',arguments:'{}'} as const;
const reviewed:Dispatch = {...original,mcp_approval_requests:[approval]};
// @ts-expect-error A decision cannot substitute for the retained proposal.
const decision:Dispatch = {...original,mcp_approval_requests:[{type:'mcp_approval_response',approve:true}]};
const inherited = {previous_response_id:'resp_original',items:[]};
const history:ToolFollowupProof['toolHistory'] = {inherited,program_dispatches:[original]};
// @ts-expect-error A pointer alone cannot provide the original tool definitions.
const reduced:Dispatch = {...original,prompt_version:{id:'p',version:'1'}};
// @ts-expect-error The stored version string must be retained.
const wrong:Dispatch = {...original,prompt_version:{...original.prompt_version,version:1}};
// @ts-expect-error Do not nest dispatches in the history of a dispatch.
const recursive:Dispatch = {...original,tool_history:{program_dispatches:[original]}};
