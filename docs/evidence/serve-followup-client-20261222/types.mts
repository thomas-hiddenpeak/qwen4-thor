import type OpenAI from 'openai';
import type {Response} from 'openai/resources/responses/responses';
import {readToolFollowup, recoverToolFollowup, type ToolFollowupProof, type ConfirmedToolAppend}
  from '../new/tools/serve_responses/tool_input_recovery.mjs';

declare const client: OpenAI;
declare const parent: Response;
declare const append: ConfirmedToolAppend;
const results = new Map([['version','794']]);
const body = {conversation:'conv_a',input:[{type:'function_call_output',output:'794'}]} as const;
const before = {conversation:'conv_a',items:[{id:'item_a'}]};
const proof = {
  before, request:{input:'read'}, responseId:parent.id,
  submissionTargets:{call_ids:['version']}, confirmedAppends:[append],
} satisfies ToolFollowupProof;
const lookup = {...proof,key:'original',capabilities:{},beta:true};
const byId = {...proof,followupId:'resp_b'};
const answer = await recoverToolFollowup(client,parent,results,body,lookup);
const done: 'completed' = answer.status;
await readToolFollowup(client,parent,results,body,byId);
const fixed = {previous_response_id:parent.id,items:before.items};
const {confirmedAppends,...standalone} = byId;
await readToolFollowup(client,parent,results,{input:body.input,previous_response_id:parent.id},
  {...standalone,before:fixed});
// @ts-expect-error A known ID is never used as a key.
await readToolFollowup(client,parent,results,body,lookup);
// @ts-expect-error The lookup requires endpoint capabilities.
await recoverToolFollowup(client,parent,results,body,{...proof,key:'original'});
// @ts-expect-error Mixing selectors is ambiguous.
await recoverToolFollowup(client,parent,results,body,{...lookup,followupId:'resp_b'});
// @ts-expect-error A fixed parent cannot borrow a mutable conversation append.
await readToolFollowup(client,parent,results,body,{...byId,before:fixed});
// @ts-expect-error Application-provided resolved items cannot replace input pages.
await readToolFollowup(client,parent,results,body,{...byId,submissionTargets:{call_ids:['a'],resolved_items:[]}});
// @ts-expect-error Confirmed writes require their original receipt.
await readToolFollowup(client,parent,results,body,{...byId,confirmedAppends:[{}]});
