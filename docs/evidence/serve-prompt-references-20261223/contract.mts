import {toolFollowupBindings, resumeToolFollowup, readToolFollowup, recoverToolFollowup,
  type ToolFollowupProof} from '../../../tools/serve_responses/tool_input_recovery.mjs';
import {readResponseTerminal, type ResponseCheckpointOptions} from '../../../tools/serve_responses/stream_client.mjs';

declare const parent: {id:string, output: {type:string}[]};
declare const client: {withOptions(): unknown};
declare const proof: ToolFollowupProof;
declare const auth: ResponseCheckpointOptions;
declare const checkpoint: string;
const submitted = {input:[{type:'function_call_output', call_id:'one', output:'794'}], stream:true};
const results = new Map([['one','794']]);
const version = {id:'pmpt1', object:'prompt.version' as const, version:'1',
  definition:{variables:{}, request:{input:'source'}}};
const selectors = {...proof, beta:true, multiAgent:true, parentPromptVersion:version, followupPromptVersion:version};
const bindings = await toolFollowupBindings(parent,results,submitted,selectors);
void readResponseTerminal([], {request:submitted, ...bindings});
const resume = {...selectors, checkpoint, followupId:'resp_b', checkpointKey:auth.key, checkpointScope:auth.scope};
const done = await resumeToolFollowup(client,parent,results,submitted,resume);
const status: 'completed' = done.status;
void readToolFollowup(client,parent,results,submitted,{...selectors,followupId:'resp_b'});
void recoverToolFollowup(client,parent,results,submitted,{...selectors,key:'original',capabilities:{}});
// @ts-expect-error No write credential on a stream GET.
void resumeToolFollowup(client,parent,results,submitted,{...resume,key:'write'});
// @ts-expect-error The numeric event position alone cannot identify the original request.
void resumeToolFollowup(client,parent,results,submitted,{...resume,checkpoint:0});
// @ts-expect-error A stable scope and key are required.
void resumeToolFollowup(client,parent,results,submitted,{...selectors,checkpoint,followupId:'resp_b'});
// @ts-expect-error The multi-agent selector must be boolean.
void resumeToolFollowup(client,parent,results,submitted,{...resume,multiAgent:1});
// @ts-expect-error Supply a retained version object, not just a version number.
void toolFollowupBindings(parent,results,submitted,{...proof,parentPromptVersion:'2'});
// @ts-expect-error The resource family must identify an immutable version.
void readToolFollowup(client,parent,results,submitted,{...resume,followupPromptVersion:{...version,object:'prompt'}});

const originals = [{id:'msg_prior',type:'message',role:'user',status:'completed',
  content:[{type:'input_text',text:'{{ literal }}'}]}] as const;
const references = {...selectors,followupPromptItems:originals};
void toolFollowupBindings(parent,results,submitted,references);
void readToolFollowup(client,parent,results,submitted,{...references,followupId:'resp_b'});
void recoverToolFollowup(client,parent,results,submitted,{...references,key:'stable',capabilities:{}});
void resumeToolFollowup(client,parent,results,submitted,{...resume,followupPromptItems:originals});
// @ts-expect-error Each independent original must have an item ID.
void toolFollowupBindings(parent,results,submitted,{...selectors,followupPromptItems:[{type:'message'}]});
