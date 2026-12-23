import assert from 'node:assert/strict';
import test from 'node:test';
import {readToolFollowup,recoverToolFollowup,resumeToolFollowup,toolFollowupBindings} from './tool_input_recovery.mjs';
import {ResponseStreamProtocolError} from './stream_client.mjs';

function setup() {
  const user = {id:'user',type:'message',role:'user',status:'completed',content:[{type:'input_text',text:'go'}]};
  const call = {id:'f',type:'function_call',call_id:'one',name:'lookup',arguments:'{}',status:'completed'};
  const parent = {id:'resp_a',object:'response',status:'completed',output:[call],conversation:{id:'c'}};
  const request = {input:'go',conversation:'c',tools:[{type:'function',name:'lookup'}]};
  const body = {conversation:'c',input:[{type:'function_call_output',output:'794'}]};
  const options = {request,responseId:'resp_a',followupId:'resp_b',limit:2,maxPages:2,beta:true,
    toolHistory:{inherited:{conversation:'c',items:[]}},
    before:{conversation:'c',items:[user,{...call}]},submissionTargets:{call_ids:['one']}};
  const client = {apiKey:'fixture',withOptions() { throw Error('Unexpected read'); }};
  return {client,parent,body,options,run:(extra={}) => readToolFollowup(client,parent,new Map([['one','794']]),
    body,{...options,...extra})};
}

test('sealed followup preserves private tools and public window', async () => {
  const {responseClientCalls} = await import('./stream_client.mjs');
  const {parent,body,options} = setup();
  delete options.followupId;
  const results = new Map([['one','794']]);
  const strict = {type:'function',name:'hidden',strict:true,parameters:{
    type:'object',required:['n'],properties:{n:{type:'integer'}}}};
  const earlier = {type:'additional_tools',role:'developer',id:'private',tools:[strict]};
  const first = options.before.items[0];
  const seal = {type:'compaction',encrypted_content:'q4tc1:seal:q4t1:opaque'};
  for (const row of [seal,{type:'reasoning',id:'seal',summary:[],encrypted_content:'q4t1:opaque'}]) {
    options.request.input = [row,{role:'user',content:'go'}];
    options.toolHistory.sealed_prefix = {encrypted_content:row.encrypted_content,items:[earlier]};
    const page = row===seal ? {...row,id:'seal'} : {...row,encrypted_content:null};
    const items = options.before.items = [page,first,parent.output[0]];
    const saved = structuredClone(options);
    const bound = await toolFollowupBindings(parent,results,body,options);
    const history = bound.toolHistory;
    assert.deepEqual(history.sealed_prefix.items,[earlier]);
    assert.deepEqual(history.inherited.items,[{...row,id:'seal'},...items.slice(1)]);
    assert.deepEqual(options,saved);
    const request = {...body,input:[{...body.input[0],call_id:'one'}]};
    const call = {...parent.output[0],id:'new',call_id:'two',name:'hidden'};
    const response = {id:'resp_b',conversation:{id:'c'},status:'completed',object:'response',output:[call]};
    assert.throws(() => responseClientCalls(response,{request,...bound}),/declaration/);
    call.arguments = '{"n":2}';
    assert.deepEqual(responseClientCalls(response,{request,...bound}),[call]);
    for (const changed of [[earlier,...items],items.slice(1),[{...page,id:'other'},...items.slice(1)]]) {
      const before = {conversation:'c',items:changed};
      await assert.rejects(toolFollowupBindings(parent,results,body,{...options,before,maxPages:3}),
        ResponseStreamProtocolError);
    }
    if (row === seal) {
      delete history.inherited.items[0].id;
      assert.throws(() => responseClientCalls(response,{request,...bound}), ResponseStreamProtocolError);
      const {persistedInputs} = await import('./stream_client.mjs');
      assert.throws(() => persistedInputs(options.request,null,'resp_a'), ResponseStreamProtocolError);
    }
    history.sealed_prefix.items[0].tools.length = 0;
    assert.deepEqual(options,saved);
  }
});

test('agent configuration binds only the submitted lookup', async () => {
  const {parent,body,options} = setup();
  delete options.followupId;
  const results = new Map([['one','794']]);
  for (const multi_agent of [null,{enabled:false},{enabled:true,max_concurrent_subagents:0}]) {
    const prior = {...options,request:{...options.request,multi_agent}};
    const expected = await toolFollowupBindings(parent,results,body,prior);
    const submitted = {...body,multi_agent};
    await assert.rejects(toolFollowupBindings(parent,results,submitted,options),ResponseStreamProtocolError);
    assert.deepEqual(await toolFollowupBindings(parent,results,submitted,{...options,multiAgent:true}),expected);
  }
  for (const key of ['parent','child']) {
    const request = {...options.request}, submitted = {...body};
    (key === 'child' ? submitted : request).multi_agent = {enabled:false,max_concurrent_subagents:0.5};
    await assert.rejects(toolFollowupBindings(parent,results,submitted,{...options,request,multiAgent:true}),
      ResponseStreamProtocolError);
  }
});

test('recovery keeps exact file search input page', async () => {
  const {readResponseInputPage} = await import('./write_client.mjs');
  const {parent,body,options} = setup(), {followupId,...proof} = options;
  const tool = {type:'file_search',vector_store_ids:['vs_docs'],ranking_options:{score_threshold:'bound'},
    filters:{type:'gte',key:'x',value:'bound'}};
  const item = {type:'additional_tools',role:'developer',id:'a',tools:[tool]};
  const limit = '0.70000000000000001';
  const raw = JSON.stringify({object:'list',data:[item],first_id:'a',last_id:'a',has_more:false})
    .replaceAll('"bound"',limit);
  const url = 'https://q4t.invalid/v1';
  const client = {withOptions:() => ({baseURL:url,buildURL:path => url+path,request() {},
    get:() => ({asResponse:async () => new Response(raw,{headers:{'content-type':'application/json'}})})})};
  const original = (await readResponseInputPage(client,'resp_x',{exactFileSearch:true})).data[0];
  assert.equal(original.tools[0].ranking_options.score_threshold.rawJSON,limit);
  proof.request.prompt = {id:'p'};
  parent.prompt = {id:'p',version:'1'};
  proof.parentPromptVersion = {...parent.prompt,object:'prompt.version',
    definition:{variables:{},request:{input:[{type:'item_reference',id:'a'}]}}};
  proof.toolHistory.referenced_items = [original];
  proof.before.items.unshift(original);
  const read = () => toolFollowupBindings(parent,new Map([['one','794']]),body,proof);
  const bindings = await read();
  assert.deepEqual(bindings.toolHistory.inherited.items[0],original);
  const retained = original.tools[0];
  for (const score_threshold of [0.7,JSON.rawJSON('0.70000000000000002')]) {
    proof.before.items[0] = {...original,tools:[{...retained,ranking_options:{score_threshold}}]};
    await assert.rejects(read(),ResponseStreamProtocolError);
  }
});

test('expand the private parent prefix once and compare it to the earlier snapshot', async () => {
  const {parent,body,options} = setup(), {followupId,...proof} = options;
  const values = new Map([['one','794']]);
  proof.request.prompt = {id:'p',variables:{word:'{{another}}'}};
  parent.prompt = {...proof.request.prompt,version:'1'};
  proof.parentPromptVersion = {id:'p',object:'prompt.version',version:'1',
    definition:{variables:{word:'string'},request:{input:'{{ word }}'}}};
  proof.before.items.unshift({id:'first',type:'message',role:'user',status:'completed',
    content:[{type:'input_text',text:'{{another}}'}]});
  const bindings = await toolFollowupBindings(parent,values,body,proof);
  assert.ok(!Object.hasOwn(bindings,'promptVersion'));
  assert.equal(proof.request.input,'go');
  assert.equal(parent.prompt.version,'1');
  proof.before.items[0].content[0].text = 'other';
  await assert.rejects(toolFollowupBindings(parent,values,body,proof),ResponseStreamProtocolError);
});

test('an empty posted catalog replaces the template even with a matching echo', async () => {
  const {parent,body,options} = setup(), {followupId,...proof} = options;
  const values = new Map([['one','794']]);
  proof.request.prompt = {id:'p'};
  parent.prompt = {id:'p',version:'1'};
  const defaults = {tools:proof.request.tools};
  delete proof.request.tools;
  proof.parentPromptVersion = {id:'p',object:'prompt.version',version:'1',
    definition:{variables:{},request:defaults}};
  await toolFollowupBindings(parent,values,body,proof);
  assert.ok(!Object.hasOwn(proof.request,'tools'));
  proof.request.tools = [];
  parent.tools = defaults.tools;
  await assert.rejects(toolFollowupBindings(parent,values,body,proof),ResponseStreamProtocolError);
});

test('a registered namespace may contain only client declarations', async () => {
  const {parent,body,options} = setup(), {followupId,...proof} = options;
  const values = new Map([['one','794']]), [child] = proof.request.tools;
  const group = {type:'namespace',name:'books',tools:[child]};
  proof.request.prompt = {id:'p'};
  parent.prompt = {id:'p',version:'1'};
  const defaults = {tools:[child,group]};
  delete proof.request.tools;
  proof.parentPromptVersion = {id:'p',object:'prompt.version',version:'1',
    definition:{variables:{},request:defaults}};
  await assert.rejects(toolFollowupBindings(parent,values,body,proof),ResponseStreamProtocolError);
  group.description = 'Books';
  await toolFollowupBindings(parent,values,body,proof);
  for (const other of [group,{...child,type:'mcp'},{...child,headers:{}},
    {...child,authorization:'private'},{...child,name:''}]) {
    defaults.tools[1] = {...group,tools:[other]};
    await assert.rejects(toolFollowupBindings(parent,values,body,proof),ResponseStreamProtocolError);
  }
});

test('keep local versions off the wire and reject unverified template input', async () => {
  const {body,run} = setup();
  const version = {id:'p',object:'prompt.version',version:'1',definition:{variables:{},request:{}}};
  for (const field of ['parent_prompt_version','followupPromptVersion']) {
    body[field] = version;
    await assert.rejects(run(),ResponseStreamProtocolError);
    delete body[field];
  }
  body.prompt = {id:'p'};
  for (const request of [{conversation:'other'},{input:[{type:'function_call'}]},
    {input:'{{missing}}'},{input:'{{no end'}]) {
    version.definition.request = request;
    await assert.rejects(run({followupPromptVersion:version}),ResponseStreamProtocolError);
  }
});

test('charge template messages to the page budget and check cache boundaries', async () => {
  const {parent,body,options} = setup(), {followupId,...proof} = options;
  const values = new Map([['one','794']]);
  const part = {type:'input_text',text:'{{x}}',prompt_cache_breakpoint:{mode:'explicit',ttl:'30m'}};
  body.prompt = {id:'p',variables:{x:{type:'input_text',text:'ok'}}};
  const request = {input:[{role:'developer',content:[part]}]};
  proof.followupPromptVersion = {id:'p',object:'prompt.version',version:'2',
    definition:{variables:{x:'input_text'},request}};
  await assert.rejects(toolFollowupBindings(parent,values,body,proof),ResponseStreamProtocolError);
  proof.request.tools[0].async = true;
  parent.output[0].async = proof.before.items[1].async = true;
  const bindings = await toolFollowupBindings(parent,values,body,proof);
  assert.deepEqual(bindings.promptVersion,proof.followupPromptVersion);
  bindings.promptVersion.definition.request.input.length = 0;
  assert.equal(request.input.length,1);
  request.input.push(request.input[0]);
  await assert.rejects(toolFollowupBindings(parent,values,body,proof),ResponseStreamProtocolError);
  request.input.pop();
  body.prompt.variables.x.prompt_cache_breakpoint = {mode:'explicit',ttl:'12h'};
  await assert.rejects(toolFollowupBindings(parent,values,body,proof),ResponseStreamProtocolError);
});

test('bind the original read and reject invalid positions before GET', async () => {
  const {client,parent,body,options} = setup();
  const values = new Map([['one','794']]);
  const {followupId,...proof} = options;
  body.stream = true;
  const bindings = await toolFollowupBindings(parent,values,body,proof);
  assert.deepEqual(bindings.toolHistory.inherited,options.before);
  bindings.toolHistory.inherited.items.length = 0;
  assert.equal(options.before.items.length,2);
  await assert.rejects(resumeToolFollowup(client,parent,values,body,{
    ...proof,followupId,checkpoint:'invalid',checkpointKey:new Uint8Array(32),checkpointScope:'task'
  }),/checkpoint/);
});

test('require an adequate page budget, the same conversation and the original call', async () => {
  const {options,run} = setup(), {before} = options;
  for (const extra of [{limit:0},{maxPages:1},{limit:true},{multiAgent:1},{followupId:'resp_'},{followupId:'resp_a'},
    {followupId:'resp_b?beta=true'},{before:{...before,conversation:'other'}},
    {before:{...before,items:before.items.slice(1)}},{toolHistory:null},
    {submissionTargets:{call_ids:['one'],resolved_items:[]}}]) {
    await assert.rejects(run(extra),ResponseStreamProtocolError);
  }
  for (const edit of [{id:'user'},{name:'other'},{call_id:'other'},{arguments:'{"x":0}'}]) {
    const items = [before.items[0],{...before.items[1],...edit}];
    await assert.rejects(run({before:{...before,items}}),ResponseStreamProtocolError);
  }
});

test('reject a conflicting text or role before starting an SDK read', async () => {
  const {options,run} = setup();
  const [user] = options.before.items;
  user.content[0].text = 'stop';
  await assert.rejects(run(),ResponseStreamProtocolError);
  user.content[0].text = 'go';
  user.role = 'developer';
  await assert.rejects(run(),ResponseStreamProtocolError);
});

test('a function call ID cannot replace an independently reviewed approval', async () => {
  const {body,options,run} = setup();
  body.input.unshift({type:'mcp_approval_response',approval_request_id:'one',approve:true});
  for (const mcpDecisions of [undefined,[],[{proposal:options.before.items[1],approve:true}]]) {
    await assert.rejects(run({mcpDecisions}),ResponseStreamProtocolError);
  }
});

test('a fixed parent requires one matching selector and a complete incoming history', async () => {
  const {parent,body,options,run} = setup();
  delete options.request.conversation;
  delete parent.conversation;
  delete options.toolHistory;
  const items = options.before.items;
  options.before = {items,previous_response_id:'resp_a'};
  body.previous_response_id = 'resp_a';
  await assert.rejects(run(),ResponseStreamProtocolError);
  delete body.conversation;
  await assert.rejects(run({before:{items,previous_response_id:'resp_other'}}),ResponseStreamProtocolError);
  await assert.rejects(run({before:{...options.before,conversation:'c'}}),ResponseStreamProtocolError);
  await assert.rejects(run({request:{...options.request,store:false}}),ResponseStreamProtocolError);
  await assert.rejects(run(),/Unexpected read/);
  parent.previous_response_id = options.request.previous_response_id = 'resp_older';
  await assert.rejects(run(),ResponseStreamProtocolError);
});

test('split agent and implicit parent result', async () => {
  const {options,parent,run} = setup();
  const [user,call] = options.before.items, prior = {...call,id:'prev',call_id:'old'};
  const agent = {type:'multi_agent_call',action:'list_agents',call_id:'agent',arguments:'{}'};
  const result = {type:'multi_agent_call_output',action:'list_agents',call_id:'agent',output:[]};
  const raw = {type:'function_call_output',output:'ok',call_id:null};
  const saved = {...raw,id:'saved',status:'completed',call_id:'old'};
  options.request.prompt = {id:'p'};
  options.request.input = [result,raw];
  parent.prompt = {id:'p',version:'1'};
  const defaults = {input:[agent]};
  options.multiAgent = true;
  options.parentPromptVersion = {id:'p',object:'prompt.version',version:'1',definition:{variables:{},request:defaults}};
  options.toolHistory.inherited.items = [user,prior];
  options.before.items = [user,prior,{...agent,id:'agent1'},{...result,id:'agent2'},saved,call];
  options.limit = 8;
  await assert.rejects(run(),/Unexpected read/);
  assert.equal(raw.call_id,null);
  delete raw.call_id;
  defaults.input.push(result);
  options.request.input = [raw];
  await assert.rejects(run(),/Unexpected read/);
  assert.equal(Object.hasOwn(raw,'call_id'),false);
  saved.call_id = 'wrong';
  await assert.rejects(run(),ResponseStreamProtocolError);
  saved.call_id = 'old';
  const other = {...prior,id:'prev2',call_id:'other'};
  options.before.items.splice(2,0,other);
  options.toolHistory.inherited.items.push(other);
  await assert.rejects(run(),ResponseStreamProtocolError);
});

test('sealed parent matches an implicit result at its public position', async () => {
  const {parent,body,options} = setup();
  const [user,call] = options.before.items;
  const earlier = {...call,id:'visible',call_id:'old'};
  const raw = {type:'function_call_output',output:'ok',call_id:null};
  const saved = {...raw,id:'saved',status:'completed',call_id:'old'};
  const seal = {type:'compaction',id:'c1',encrypted_content:'q4tc1:c1:q4t1:opaque'};
  options.toolHistory.sealed_prefix = {encrypted_content:seal.encrypted_content,
    items:[{...call,id:'prior',call_id:'hidden'}]};
  options.request.input = [seal,user,earlier,raw];
  options.before.items = [seal,user,earlier,saved,call];
  options.limit = 4;
  delete options.followupId;
  const bind = () => toolFollowupBindings(parent,new Map([['one','794']]),body,options);
  assert.deepEqual((await bind()).toolHistory.inherited,options.before);
  assert.equal(raw.call_id,null);
  saved.call_id = 'hidden';
  await assert.rejects(bind(),ResponseStreamProtocolError);
  options.request.input.splice(2,1);
  options.before.items.splice(2,1);
  await assert.rejects(bind(),ResponseStreamProtocolError);
});

test('check implicit parent targets without rewriting a null selector', async () => {
  const {options,run} = setup();
  const [user,call] = options.before.items;
  const earlier = {...call,id:'prev',call_id:'old'};
  const raw = {type:'function_call_output',output:'ok',call_id:null};
  const saved = {...raw,id:'saved',status:'completed',call_id:'old'};
  options.request.input = [raw];
  options.toolHistory.inherited.items = [user,earlier];
  options.before.items = [user,earlier,saved,call];
  options.limit = 5;
  await assert.rejects(run(),/Unexpected read/);
  assert.equal(options.request.input[0].call_id,null);
  delete saved.call_id;
  await assert.rejects(run(),ResponseStreamProtocolError);
});

test('program dispatch survives a partial append and async child', async () => {
  const {responseToolOutputs, responseClientCalls} = await import('./stream_client.mjs');
  const {options,parent,body} = setup();
  delete options.followupId;
  const caller = {type:'program',caller_id:'owner'};
  const program = {type:'program',id:'p',call_id:'owner',fingerprint:'proof',code:'read()'};
  const earlier = {type:'function_call',id:'f0',call_id:'old',name:'earlier',arguments:'{}',status:'completed'};
  Object.assign(options.request.tools[0],{async:true,allowed_callers:['programmatic'],output_schema:{type:'integer'}});
  options.request.tools.push({type:'function',name:'earlier'},{type:'programmatic_tool_calling'});
  parent.tools = structuredClone(options.request.tools);
  Object.assign(parent.output[0],{async:true,caller});
  Object.assign(body.input[0],{call_id:'one',caller});
  parent.output.unshift(program);
  parent.output.push(earlier);
  const result = {type:'function_call_output',output:'first',call_id:'old'};
  const entry = {...result,id:'early',status:'completed'};
  const receipt = {object:'list',data:[entry],first_id:'early',last_id:'early',has_more:false};
  options.limit = 3;
  options.before.items = [options.before.items[0],...structuredClone(parent.output),{...entry}];
  options.confirmedAppends = [{conversation:'c',results:new Map([['old','first']]),targets:{call_ids:['old']},
    submitted:{items:[result]},receipt}];
  const before = structuredClone({parent,body,options});
  const bind = () => toolFollowupBindings(parent,new Map([['one','794']]),body,options);
  const bound = await bind();
  assert.deepEqual({parent,body,options},before);
  const [proof] = bound.toolHistory.program_dispatches;
  assert.deepEqual(proof.tool_history,options.toolHistory);
  assert.deepEqual(proof.request,options.request);
  const child = {...parent.output[1],id:'fc2',call_id:'two'};
  const reply = {...parent,id:'resp_b',output:[child]};
  delete reply.tools;
  const args = {request:body,responseId:reply.id,...bound};
  assert.deepEqual(responseToolOutputs(reply,new Map([['two','795']]),args)[0].caller,caller);
  assert.throws(() => responseToolOutputs(reply,new Map([['two','false']]),args),ResponseStreamProtocolError);
  for (const change of [{async:false},{name:'earlier'}]) {
    assert.throws(() => responseClientCalls({...reply,output:[{...child,...change}]},args),ResponseStreamProtocolError);
  }
  entry.output = 'changed';
  await assert.rejects(bind(),ResponseStreamProtocolError);
  options.request.tools[0].name = 'changed';
  assert.equal(proof.request.tools[0].name,'lookup');
});

test('program dispatch keeps the original implicit result and flat history', async () => {
  const {responseClientCalls} = await import('./stream_client.mjs');
  const {options,parent,body} = setup();
  delete options.followupId;
  options.limit = 10;
  const {request,toolHistory} = options;
  request.tools[0].allowed_callers = ['programmatic'];
  request.tools.push({type:'programmatic_tool_calling'});
  const old = {type:'program',id:'p',call_id:'old',fingerprint:'proof',code:'a()'};
  const call = {...parent.output[0],id:'earlier',call_id:'before',caller:{type:'program',caller_id:'old'}};
  const previous = {input:'earlier',tools:structuredClone(request.tools)};
  const response = {object:'response',id:'resp_prior',status:'completed',
    tools:structuredClone(request.tools),output:[old,call]};
  toolHistory.program_dispatches = [{request:previous,response_id:response.id,response}];
  toolHistory.inherited.items = structuredClone(response.output);
  request.input = [{type:'function_call_output',caller:call.caller,output:'done'}];
  const saved = {...request.input[0],id:'earlier-result',call_id:'before',status:'completed'};
  const current = {...old,id:'q',call_id:'new',fingerprint:'second'};
  const owner = {type:'program',caller_id:'new'};
  parent.tools = structuredClone(request.tools);
  parent.output[0].caller = body.input[0].caller = owner;
  body.input[0].call_id = 'one';
  parent.output.unshift(current);
  options.before.items = structuredClone([old,call,saved,...parent.output]);
  const bind = () => toolFollowupBindings(parent,new Map([['one','794']]),body,options);
  const args = await bind();
  const [first,last] = args.toolHistory.program_dispatches;
  assert.deepEqual(first,toolHistory.program_dispatches[0]);
  assert.deepEqual(last.tool_history,{inherited:toolHistory.inherited});
  assert.ok(!Object.hasOwn(last.request.input[0],'call_id'));
  assert.ok(!Object.hasOwn(request.input[0],'call_id'));
  for (const caller of [owner,call.caller]) {
    const issued = {...call,id:'again',call_id:'another',caller};
    const follow = {...parent,id:'resp_b',output:[issued]};
    delete follow.tools;
    assert.deepEqual(responseClientCalls(follow,{request:body,...args}),[issued]);
  }
  request.prompt = {id:'reg'};
  parent.prompt = {id:'reg',version:'1'};
  const version = {id:'reg',version:'1',object:'prompt.version',definition:{variables:{},request:{tools:request.tools}}};
  delete request.tools;
  options.parentPromptVersion = version;
  const registered = await bind();
  assert.ok(!Object.hasOwn(registered,'promptVersion'));
  const record = registered.toolHistory.program_dispatches.at(-1);
  assert.deepEqual(record.prompt_version,version);
  assert.ok(!Object.hasOwn(record.request,'tools'));
  const issued = {...call,id:'again',call_id:'another',caller:owner};
  const follow = {id:'resp_b',object:'response',status:'completed',conversation:{id:'c'},output:[issued]};
  const read = () => responseClientCalls(follow,{request:body,...registered});
  assert.deepEqual(read(),[issued]);
  for (const wrong of [null,{...version,version:'2'},{...version,id:'other'},
    {...version,definition:{variables:{},request:{tools:[]}}}]) {
    record.prompt_version = wrong;
    assert.throws(read,ResponseStreamProtocolError);
  }
  delete record.prompt_version;
  assert.throws(read,ResponseStreamProtocolError);
  request.tools = [];
  await assert.rejects(bind(),ResponseStreamProtocolError);
  delete request.tools;
  delete parent.tools;
  await assert.rejects(bind(),ResponseStreamProtocolError);
});

test('program dispatch keeps its own registered approval', async () => {
  const {responseClientCalls} = await import('./stream_client.mjs');
  const {options,parent,body} = setup();
  delete options.followupId;
  options.limit = 10;
  const proposal = {type:'mcp_approval_request',id:'ask',name:'read',server_label:'project',arguments:'{"line":1}'};
  const decision = {type:'mcp_approval_response',id:'decision',request_id:'ask',approval_request_id:'ask',approve:true};
  const receipt = {...proposal,type:'mcp_call',id:'m',status:'completed',approval_request_id:'ask',output:'read'};
  const program = {type:'program',id:'p',call_id:'owner',fingerprint:'proof',code:'read()'};
  options.request.prompt = {id:'reg'};
  options.request.tools[0].allowed_callers = ['programmatic'];
  options.request.tools.push({type:'programmatic_tool_calling'},
    {type:'mcp',server_label:'project',server_url:'https://example.org'});
  parent.tools = structuredClone(options.request.tools);
  parent.prompt = {id:'reg',version:'1'};
  const definition = {variables:{},request:{input:[proposal,decision]}};
  options.parentPromptVersion = {id:'reg',version:'1',object:'prompt.version',definition};
  options.parentMcpApprovalRequests = [{...proposal}];
  parent.output[0].caller = body.input[0].caller = {type:'program',caller_id:'owner'};
  body.input[0].call_id = 'one';
  parent.output.unshift(receipt,program);
  options.before.items = structuredClone([proposal,decision,options.before.items[0],...parent.output]);
  const issued = {...parent.output.at(-1),id:'again',call_id:'two'};
  const follow = {id:'resp_b',object:'response',status:'completed',conversation:{id:'c'},output:[issued]};
  const bound = await toolFollowupBindings(parent,new Map([['one','794']]),body,options);
  assert.equal(bound.mcpApprovalRequests,undefined);
  options.parentMcpApprovalRequests[0].arguments = '{}';
  const read = () => responseClientCalls(follow,{request:body,...bound});
  assert.deepEqual(read(),[issued]);
  const [record] = bound.toolHistory.program_dispatches;
  assert.deepEqual(record.mcp_approval_requests,[proposal]);
  for (const other of [[], null, [{...proposal,arguments:'{}'}], [{...proposal,id:'other'}]]) {
    record.mcp_approval_requests = other;
    assert.throws(read,ResponseStreamProtocolError);
  }
  delete record.mcp_approval_requests;
  bound.mcpApprovalRequests = [proposal];
  assert.throws(read,ResponseStreamProtocolError);
});

test('program dispatch expires only with its last sibling', async () => {
  const {options,parent,body} = setup();
  delete options.followupId;
  options.limit = 10;
  const first = {type:'program',id:'p',call_id:'owner',fingerprint:'one',code:'a()'};
  const other = {...first,id:'q',call_id:'second',fingerprint:'two'};
  const tools = [{type:'programmatic_tool_calling'}];
  const request = {input:'prior',tools,parallel_tool_calls:true};
  const response = {object:'response',id:'resp_prior',status:'completed',tools,output:[first,other]};
  const record = {request,response_id:response.id,response};
  options.toolHistory.program_dispatches = [record];
  options.toolHistory.inherited.items = structuredClone(response.output);
  options.before.items.unshift(...structuredClone(response.output));
  const bind = () => toolFollowupBindings(parent,new Map([['one','794']]),body,options);
  for (const [i,program] of response.output.entries()) {
    const ended = {type:'program_output',id:'end'+i,call_id:program.call_id,
      status:i === 0 ? 'completed' : 'incomplete',result:''};
    parent.output.splice(i,0,ended);
    options.before.items.splice(3+i,0,{...ended});
    const {toolHistory} = await bind();
    if (i) assert.ok(!Object.hasOwn(toolHistory,'program_dispatches'));
    else assert.deepEqual(toolHistory.program_dispatches,[record]);
  }
  first.fingerprint = 'altered';
  await assert.rejects(bind(),ResponseStreamProtocolError);
});

test('a late tool needs the complete independently confirmed earlier write', async () => {
  const {options,parent,body,run} = setup();
  options.limit = 3;
  const call = {type:'function_call',name:'earlier',id:'f0',call_id:'old',status:'completed',arguments:'{}'};
  options.request.tools[0].async = parent.output[0].async = options.before.items[1].async = true;
  options.request.tools.push({type:'function',name:'earlier'});
  parent.output.push(call);
  const out = {type:'function_call_output',output:'first',call_id:'old'};
  const entry = {...out,id:'early',status:'completed'};
  options.before.items.push({...call},{...entry});
  const receipt = {object:'list',data:[entry],first_id:'early',last_id:'early',has_more:false};
  const batch = {conversation:'c',results:new Map([['old','first']]),targets:{call_ids:['old']},
    submitted:{items:[out]},receipt};
  await assert.rejects(run({confirmedAppends:[batch]}),/Unexpected read/);
  assert.equal(Object.hasOwn(body.input[0],'call_id'),false);
  assert.deepEqual(batch.targets,{call_ids:['old']});
  receipt.has_more = true;
  for (const confirmedAppends of [null,[],['old'],[batch]]) {
    await assert.rejects(run({confirmedAppends}),ResponseStreamProtocolError);
  }
});

test('keep key lookups distinct from known-ID reads', async () => {
  const {client,parent,body,options,run} = setup();
  const values = new Map([['one','794']]);
  const key = {key:'original',capabilities:{}};
  await assert.rejects(recoverToolFollowup(client,parent,values,body,{...options,...key}),/Unexpected follow-up ID/);
  await assert.rejects(run(key),ResponseStreamProtocolError);
  delete options.followupId;
  client.withOptions = () => ({apiKey:'fixture'});
  await assert.rejects(recoverToolFollowup(client,parent,values,body,{...options,...key}),/lookup is unavailable/);
  assert.equal(Object.hasOwn(body.input[0],'call_id'),false);
});

test('refuse a copied SDK that changes the operation owner', async () => {
  const {client,run} = setup();
  client.withOptions = () => ({apiKey:'changed'});
  await assert.rejects(run(),/private SDK copy/);
});

test('pin project defaults on the initial SDK reader and its derived copies', async () => {
  const {client,run} = setup();
  const values = ['original'];
  client._options = {defaultHeaders:{'x-project':values}};
  client.withOptions = () => {
    const view = {apiKey:'fixture',_options:{defaultHeaders:{'x-env':'other'}},
      withOptions:() => ({apiKey:'fixture',_options:{defaultHeaders:{'x-env':'other'}}})};
    view.responses = {retrieve() {
      values[0]='changed';
      const child = view.withOptions({maxRetries:0});
      assert.deepEqual(child._options.defaultHeaders,{'x-project':['original']});
      child._options.defaultHeaders['x-project'].pop();
      assert.deepEqual(view._options.defaultHeaders,{'x-project':['original']});
      assert.deepEqual(client._options.defaultHeaders,{'x-project':['changed']});
      throw Error('checked reader');
    }};
    return view;
  };
  await assert.rejects(run(),/checked reader/);
});

test('no retry or page read if the response GET disconnects', async () => {
  const {client,body,options,run} = setup();
  const calls = [];
  client.withOptions = config => {
    assert.deepEqual(config,{apiKey:'fixture',maxRetries:0});
    return {apiKey:'fixture',responses:{retrieve(id,query) {
      calls.push([id,query]);
      throw Error('lost response');
    }}};
  };
  await assert.rejects(run(),/lost response/);
  assert.deepEqual(calls,[['resp_b',{beta:'true'}]]);
  assert.equal(Object.hasOwn(body.input[0],'call_id'),false);
  assert.equal(Object.hasOwn(options.submissionTargets,'resolved_items'),false);
});
