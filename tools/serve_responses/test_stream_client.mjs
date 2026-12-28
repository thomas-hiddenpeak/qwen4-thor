import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
import { createHash, createHmac } from 'node:crypto';
import test from 'node:test';
import { AssistantStreamError, readAssistantMessages, readResponseTerminal, ResponseStreamCursor, ResponseStreamError,
  inspectCompactArchive, readCompactWindow, readResponseResource, responseClientCalls, responseStructuredText,
  responseMcpDecisions, responseToolOutputs, verifiedResponseToolSubmission, ResponseStreamProtocolError,
  recoverStoredWrite, recoverStoredResponse, retrieveStoredResponse, resumeStoredResponse, replayStoredResponse,
  cancellationInclude, cancelBackgroundResponse, ResponsePending } from './stream_client.mjs';

test('turn receipts precede tool handoff and lookup', async () => {
  const change = id => ({id,type:'reasoning',action:'removed',reason:'turn_boundary'});
  const item = id => ({type:'reasoning',id,summary:[{type:'summary_text',text:'prior'}]});
  const call = {type:'function_call',id:'fc_a',call_id:'new',name:'read',arguments:'{}',status:'completed'};
  const reasoning = {context:'current_turn'};
  const reply = {object:'response',id:'resp_a',status:'completed',output:[call],reasoning};
  const request = {input:[{role:'user',content:'old'},item('rs_z'),{...item('rs_empty'),summary:[]},item('rs_a'),
    {role:'user',content:'new'},item('rs_active')],tools:[{type:'function',name:'read'}],reasoning};
  const valid = [change('rs_z'),change('rs_a')], [first,second] = valid;
  const full = {...reply,input_transformations:valid};
  for (const r of [reply,full]) assert.deepEqual(responseClientCalls(r,{request}), [call]);
  for (const bad of [null, [], 'x', [null], Array(2), [first], [second,first], [first,first],
    [...valid,change('rs_active')], [first,change('rs_empty'),second], [first,change('rs_unknown')],
    [{...first,type:'message'}], [{...first,action:'kept'}], [{...first,reason:'prefix_mismatch'}],
    [{...first,id:''}], [{...first,text:'private'}], [{...first,id:'bad/ID'}], [{...first,id:'x'.repeat(129)}]]) {
    assert.throws(() => responseClientCalls({...reply,input_transformations:bad},{request}),
      e => e instanceof ResponseStreamProtocolError && !e.message.includes('private'));
  }
  for (const context of ['all_turns','auto']) {
    assert.throws(() => responseClientCalls({...full,reasoning:{context}},
      {request:{...request,reasoning:{context}}}),ResponseStreamProtocolError);
  }
  assert.throws(() => responseClientCalls(full,{request:{...request,input:'query'}}),ResponseStreamProtocolError);
  let sent = 0;
  const client = {responses:{retrieve(){++sent;}}};
  await assert.rejects(async () => retrieveStoredResponse(client,
    {...request,input_transformations:valid},{responseId:'resp_a'}),ResponseStreamProtocolError);
  assert.equal(sent,0);
  const ref = {...request,input:[{type:'item_reference',id:'rs_z'},{role:'user',content:'new'}]};
  assert.deepEqual(responseClientCalls({...reply,input_transformations:[first]},{request:ref}),[call]);
  assert.throws(() => responseClientCalls(full,{request:ref}),ResponseStreamProtocolError);
  const generated = change('item_'+'a'.repeat(32));
  const anon = {...request,input:[item('rs_z'),item(),item('rs_a'),{role:'user',content:'new'}]};
  delete anon.input[1].id;
  const correct = {...reply,input_transformations:[first,generated,second]};
  assert.deepEqual(responseClientCalls(correct,{request:anon}),[call]);
  for (const bad of [valid,[first,change('rs_other'),second],[generated,...valid],[...valid,generated]]) {
    assert.throws(() => responseClientCalls({...reply,input_transformations:bad},{request:anon}),
      ResponseStreamProtocolError);
  }
});

test('turn receipts respect local prompt history and reference evidence', () => {
  const call = {type:'function_call',id:'fc_a',call_id:'new',name:'read',arguments:'{}',status:'completed'};
  const reasoning = {context:'current_turn'};
  const request = {input:'Q',tools:[{type:'function',name:'read'}],reasoning};
  const reply = {object:'response',id:'resp_a',status:'completed',output:[call],reasoning};
  const removed = {id:'rs_old',type:'reasoning',action:'removed',reason:'turn_boundary'};
  const old = {type:'reasoning',id:'rs_old',summary:[{type:'summary_text',text:'prior'}]};
  const msg = {type:'message',id:'rs_old',status:'completed',role:'user',content:[{type:'input_text',text:'hi'}]};
  const prompt = {id:'p',version:'1'}, previous = {previous_response_id:'resp_prev'};
  const reference = {input:[{type:'item_reference',id:'rs_old'},{role:'user',content:'Q'}]};
  for (const present of [false,true]) {
    const items = present ? [old] : [];
    const promptVersion = {...prompt,object:'prompt.version',definition:{variables:{},request:{input:items}}};
    for (const [fields,echo,opts] of [
      [{prompt},{prompt},{promptVersion}],
      [previous,previous,{toolHistory:{inherited:{...previous,items}}}],
      [reference,{},{toolHistory:{referenced_items:[present ? old : msg]}}],
    ]) {
      const args = {request:{...request,...fields},...opts}, res = {...reply,...echo};
      assert.deepEqual(responseClientCalls(res,args),[call]);
      const changed = {...res,input_transformations:[removed]};
      if (present) assert.deepEqual(responseClientCalls(changed,args),[call]);
      else assert.throws(() => responseClientCalls(changed,args),/input transformations/);
    }
  }
});

test('turn receipts skip wait_agent child messages', () => {
  const user = {role:'user',content:'ask'};
  const old = {type:'reasoning',id:'rs_old',summary:[{type:'summary_text',text:'prior'}]};
  const parts = [{type:'output_text',text:'794',annotations:[]}], pair = {call_id:'wait',action:'wait_agent'};
  const call = {...pair,type:'multi_agent_call',arguments:'{"target":"root/reader"}'};
  const child = {type:'message',id:'child',role:'assistant',agent:{agent_name:'root/reader'},
    status:'completed',content:parts};
  const result = {...pair,type:'multi_agent_call_output',output:parts};
  const reasoning = {context:'current_turn'}, request = {input:[user,old,call,child,result],reasoning};
  const answer = {object:'response',id:'resp_a',status:'completed',output:[],reasoning};
  const receipt = {...answer,input_transformations:[
    {id:'rs_old',type:'reasoning',action:'removed',reason:'turn_boundary'}]};
  assert.deepEqual(responseClientCalls(answer,{request}),[]);
  assert.throws(() => responseClientCalls(receipt,{request}),/input transformations/);
  request.input.push({role:'user',content:'next'});
  assert.deepEqual(responseClientCalls(receipt,{request}),[]);
});

test('turn receipts use the MCP decision as a user turn', () => {
  const old = {type:'reasoning',id:'rs_old',summary:[{type:'summary_text',text:'prior'}]};
  const proposal = {type:'mcp_approval_request',id:'ask',server_label:'project',name:'read',arguments:'{}'};
  const decision = {type:'mcp_approval_response',approval_request_id:'ask',approve:true};
  const result = {...proposal,type:'mcp_call',id:'m',approval_request_id:'ask',status:'completed',output:'ok'};
  const request = {input:[old,proposal,decision],tools:[{type:'mcp',server_label:'project'}],
    reasoning:{context:'current_turn'},tool_choice:'none'};
  const change = {id:'rs_old',type:'reasoning',action:'removed',reason:'turn_boundary'};
  const reply = {object:'response',id:'resp_a',status:'completed',output:[],
    reasoning:request.reasoning,input_transformations:[change]};
  assert.deepEqual(responseClientCalls({...reply,output:[result]},{request}),[]);
  const root = {type:'message',id:'root',role:'assistant',agent:{agent_name:'root'},status:'completed',
    content:[{type:'output_text',text:'answer',annotations:[]}]};
  for (const item of [proposal,root]) {
    assert.throws(() => responseClientCalls(reply,{request:{...request,input:[old,item]}}),/input transformations/);
  }
});

test('turn receipts survive a cursor and partial progress', async () => {
  const auth = {scope:'turns',key:Buffer.alloc(32,'q')};
  const first = {id:'rs_private',type:'reasoning',action:'removed',reason:'turn_boundary'};
  const change = {...first,id:'rs_other'};
  const item = {id:'resp_a',input_transformations:[first]};
  const created = {type:'response.created',sequence_number:0,response:item};
  const progress = {type:'response.in_progress',sequence_number:1,response:{id:'resp_a'}};
  const final = {type:'response.completed',sequence_number:2,
    response:{...item,object:'response',status:'completed',output:[]}};
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal([created,progress],{cursor}),/before a terminal/);
  const token = cursor.checkpoint(auth);
  assert.ok(token.startsWith('q4t_rc5.') && token.length <= 512 && !token.includes('rs_private'));
  for (const saved of [cursor, ResponseStreamCursor.fromCheckpoint(token,{...auth,responseId:'resp_a'})]) {
    for (const edits of [{},{input_transformations:[change]}]) {
      const bad = {id:'resp_a',object:'response',status:'completed',output:[],...edits};
      await assert.rejects(readResponseTerminal([{...final,response:bad}],{cursor:saved}),ResponseStreamProtocolError);
      assert.equal(saved.checkpoint(auth),token);
    }
    assert.equal(await readResponseTerminal([final],{cursor:saved}),final.response);
  }
  const early = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal([created,{...progress,response:{...item,input_transformations:[change]}},
    final],{cursor:early}),ResponseStreamProtocolError);
  assert.equal(early.sequence_number,0);
});

test('turn receipts cross-language checkpoint vectors', () => {
  const path = new URL('../../tests/fixtures/responses_fields/turn_checkpoints.json',import.meta.url);
  const auth = {scope:'turns',key:Buffer.alloc(32,'q')};
  const tokens = JSON.parse(readFileSync(path));
  assert.equal(tokens.length,2);
  assert.equal(tokens[1].length,511);
  for (const [i,token] of tokens.entries()) {
    const restored = ResponseStreamCursor.fromCheckpoint(token,{...auth,responseId:'resp_a'});
    assert.equal(restored.sequence_number,i === 0 ? 1 : Number.MAX_SAFE_INTEGER);
    assert.equal(restored.checkpoint(auth),token);
    assert.throws(() => ResponseStreamCursor.fromCheckpoint(token,{...auth,responseId:'resp_b'}),
      ResponseStreamProtocolError);
  }
});

test('background options precede tool dispatch and recovery', async () => {
  const call = {type:'function_call',id:'fc_a',call_id:'new',name:'read',arguments:'{}',status:'completed'};
  const reply = {object:'response', id:'resp_a', status:'completed', output:[call]};
  const base = {input:'query',tools:[{type:'function', name:'read'}]};
  const hint = 'opaque-group';
  for (const completion_window of ['2h','8h']) {
    const partial = {background_options:{completion_window, continuation_id:hint}};
    assert.deepEqual(responseClientCalls(reply,{request:partial}),[call]);
    assert.throws(() => responseClientCalls({...reply,background:false},{request:partial}), ResponseStreamProtocolError);
    const standard = {...reply,background:true,service_tier:'default'};
    assert.deepEqual(responseClientCalls(standard,{request:partial}),[call]);
    for (const service_tier of ['priority','auto',null])
      assert.throws(() => responseClientCalls({...standard,service_tier},{request:partial}),ResponseStreamProtocolError);
    assert.throws(() => responseClientCalls(reply,{request:{...partial,stream_options:{}}}), ResponseStreamProtocolError);
    for (const service_tier of [undefined,null,'auto','default']) {
      const request = {...base,...partial,background:true,service_tier,stream:null};
      assert.deepEqual(responseClientCalls(reply,{request}),[call]);
    }
  }
  for (const background_options of [undefined,{}, {completion_window:'soonest'}, {continuation_id:''},
    {continuation_id:'甲😀'}, {completion_window:undefined, continuation_id:undefined, ignored:undefined}]) {
    assert.deepEqual(responseClientCalls(reply,{request:{...base,stream:true,background_options}}),[call]);
  }
  const extended = {...base,background_options:{completion_window:'8h',continuation_id:hint}};
  const bad = [null,false,[],new Date(),{unknown:hint},{completion_window:null},{completion_window:'24h'},
    {continuation_id:null},{continuation_id:1},{continuation_id:String.fromCharCode(0xd800)}]
    .map(background_options => ({...base,background_options}));
  bad.push(extended, {...extended,background:null}, {...extended,background:false},
    {...extended,background:true,stream:true},
    ...['priority','fast','flex','ultrafast','scale'].map(service_tier => ({...extended,background:true,service_tier})));
  for (const request of bad) {
    assert.throws(() => responseClientCalls(reply,{request}), error =>
      error instanceof ResponseStreamProtocolError && !error.message.includes(hint));
    const cursor = new ResponseStreamCursor('resp_a',0);
    const client = {get responses() { assert.fail('unexpected SDK access'); }};
    for (const [read,opts] of [[retrieveStoredResponse,{responseId:'resp_a'}],
      [cancelBackgroundResponse,{responseId:'resp_a'}],[resumeStoredResponse,{cursor}],[replayStoredResponse,{cursor}]]) {
      await assert.rejects(read(client,request,{...opts,beta:true}),ResponseStreamProtocolError);
    }
    assert.deepEqual([cursor.sequence_number,cursor.terminal],[0,false]);
  }
});

test('stream controls precede tool dispatch and recovery', async () => {
  const call = {type:'function_call',id:'fc_a',call_id:'new',name:'read',arguments:'{}',status:'completed'};
  const reply = {object:'response',id:'resp_a',status:'completed',output:[call]};
  const base = {input:'query',tools:[{type:'function', name:'read'}],stream:true};
  const pair = {request_id:'r_'+'0'.repeat(126), cancel_token:'a'.repeat(64)};
  for (const extra of [{stream:null,stream_options:null},{stream_options:{}},
    {stream_options:{include_obfuscation:false}}, {stream_options:{include_obfuscation:undefined}},
    {seed:null,request_timeout_ms:null},{seed:Number.MIN_SAFE_INTEGER,request_timeout_ms:1},
    {seed:Number.MAX_SAFE_INTEGER,request_timeout_ms:10800000},{seed:1e18},pair]) {
    assert.deepEqual(responseClientCalls(reply,{request:{...base,...extra}}),[call]);
  }
  assert.deepEqual(responseClientCalls(reply,{request:{stream_options:{}}}),[call]);
  const bad = [{stream:1},{stream_options:1},{stream_options:[]},{stream:false,stream_options:{}},
    {stream:null,stream_options:{}},{stream_options:{include_usage:false}},
    {stream_options:{include_obfuscation:null}},{stream_options:{include_obfuscation:0}},
    {seed:false},{seed:2**63},{seed:-(2**63)},{seed:0.1},{seed:'3'},{request_timeout_ms:false},
    {request_timeout_ms:0},{request_timeout_ms:10800001},{request_timeout_ms:1.5},{request_timeout_ms:'1'},
    {request_id:'r'},{cancel_token:pair.cancel_token},{request_id:null,cancel_token:null},
    ...['','r\n','0'.repeat(129),'chatcmpl-auto-x','cmpl-auto-0'].map(request_id => ({...pair,request_id})),
    ...['A'.repeat(64),'0'.repeat(63),'x'.repeat(64),'0'.repeat(64)+'\n',null].map(cancel_token => ({...pair,cancel_token}))];
  for (const extra of bad) {
    const request = {...base,...extra};
    assert.throws(() => responseClientCalls(reply,{request}),
      e => e instanceof ResponseStreamProtocolError && !e.message.includes(pair.cancel_token));
    const cursor = new ResponseStreamCursor('resp_a',0);
    const client = {get responses() { assert.fail('unexpected SDK access'); }};
    for (const [read,opts] of [[retrieveStoredResponse,{responseId:'resp_a'}],
      [cancelBackgroundResponse,{responseId:'resp_a'}],[resumeStoredResponse,{cursor}],[replayStoredResponse,{cursor}]]) {
      await assert.rejects(read(client,{...request,background:true},{...opts,beta:true}),ResponseStreamProtocolError);
    }
    assert.deepEqual([cursor.sequence_number,cursor.terminal],[0,false]);
  }
  assert.throws(() => responseClientCalls(reply,{request:{input:'query',stream_options:{}}}),ResponseStreamProtocolError);
});

test('stream controls forward only for stream GET', async () => {
  for (const setting of [true,false,undefined]) {
    const calls = [];
    const client = {responses:{retrieve(id,query) { calls.push(query); throw Error('lost'); }}};
    const cursor = new ResponseStreamCursor('resp_a',0);
    const extra = setting === undefined ? {} : {include_obfuscation:setting};
    const request = {input:'query',stream:true,stream_options:{...extra}};
    const include = ['reasoning.encrypted_content'];
    for (const read of [resumeStoredResponse,replayStoredResponse]) {
      await assert.rejects(read(client,request,{cursor,beta:true,retrievalInclude:include}),/lost/);
    }
    await assert.rejects(retrieveStoredResponse(client,request,{responseId:'resp_a'}),/lost/);
    assert.deepEqual(calls,[{stream:true,starting_after:0,include,beta:'true',...extra},
      {stream:true,include,beta:'true',...extra},{}]);
    assert.equal(cursor.sequence_number,0);
  }
});

test('image policy before dispatch and recovery', async () => {
  const image = {type:'input_image',file_id:'file_a',detail:'auto'};
  const message = {role:'user',content:[image]};
  const call = {type:'function_call',id:'fc_a',call_id:'new',name:'read',arguments:'{}',status:'completed'};
  const reply = {object:'response',id:'resp_a',status:'completed',output:[call]};
  const base = {input:[message],tools:[{type:'function', name:'read'}]};
  const enabled = {context_compression:'enabled'}, disabled = {context_compression:'disabled'};
  const auto = {context_compression:'auto'};
  const old = {type:'function_call_output',call_id:'old',output:[image,image]};
  for (const [change,expected] of [
    [{},undefined],[{image:{}},disabled],[{image:auto},disabled],[{image:enabled},enabled],
    [{input:[message,message]},enabled],[{input:[{...message,content:[image,image]}],image:auto},enabled],
    [{input:[message,message],image:disabled},disabled],[{input:[old,message],image:auto},disabled],
  ]) {
    const request = {...base,...change};
    for (const echo of [undefined,enabled,disabled,auto,{},null,{...enabled,extra:false}]) {
      const item = echo === undefined ? reply : {...reply,image:echo};
      if (echo === expected) assert.deepEqual(responseClientCalls(item,{request}),[call]);
      else assert.throws(() => responseClientCalls(item,{request}),/image/);
    }
  }
  const client = new Proxy({},{get(){throw Error('unexpected SDK access');}});
  for (const bad of [null,false,[],{context_compression:null},{context_compression:'low'},{...enabled,other:0}]) {
    const body = {...base,image:bad,background:true,stream:true};
    for (const beta of [false,true]) {
      const cursor = new ResponseStreamCursor('resp_a',1);
      const options = {responseId:'resp_a',beta};
      await assert.rejects(retrieveStoredResponse(client,body,options),/image/);
      await assert.rejects(cancelBackgroundResponse(client,body,options),/image/);
      await assert.rejects(resumeStoredResponse(client,body,{cursor,beta}),/image/);
      assert.deepEqual([cursor.sequence_number,cursor.terminal],[1,false]);
    }
  }
});

test('image policy requires an echo for multiple images even with partial options', async () => {
  const image = {type:'input_image',file_id:'file_a',detail:'auto'};
  const picture = {role:'user',content:[image]};
  const call = {type:'function_call',id:'fc_a',call_id:'new',name:'read',arguments:'{}',status:'completed'};
  const request = {input:[picture,picture],tools:[{type:'function',name:'read'}],previous_response_id:'prev'};
  const reply = {object:'response',id:'resp_a',previous_response_id:'prev',status:'completed',output:[call]};
  for (const mode of ['disabled','enabled']) {
    const resource = {...reply,image:{context_compression:mode}};
    assert.deepEqual(responseClientCalls(resource,{request}),[call]);
  }
  assert.deepEqual(responseClientCalls(reply,{request:{...request,input:[picture]}}),[call]);
  const resource = {...reply,output:[],image:{context_compression:'enabled'}};
  const first = {type:'response.created',sequence_number:0,response:{id:'resp_a',status:'in_progress'}};
  const last = {type:'response.completed',sequence_number:1,response:resource};
  const cursor = new ResponseStreamCursor();
  assert.equal(await readResponseTerminal([first,last],{request,cursor}),resource);
  assert.throws(() => responseClientCalls(reply,{request}),/image/);
});

test('image policy checks expanded user inputs', () => {
  const user = {role:'user',content:[{type:'input_image',detail:'auto',file_id:'file_a'}]};
  const prompt = {id:'pmpt_a',version:'1'};
  const promptVersion = {...prompt,object:'prompt.version',definition:{variables:{},request:{input:[user]}}};
  const request = {input:[user],prompt,image:{}};
  const enabled = {context_compression:'enabled'}, disabled = {context_compression:'disabled'};
  const reply = {object:'response',id:'resp_a',status:'completed',output:[],prompt,image:enabled};
  assert.equal(readResponseResource(reply,{request,promptVersion}),reply);
  assert.throws(() => readResponseResource({...reply,image:disabled},{request,promptVersion}),/image/);
  for (const image of [enabled,disabled]) {
    const item = {...reply,image};
    assert.equal(readResponseResource(item,{request}),item);
  }
  promptVersion.definition.request.image = enabled;
  assert.throws(() => readResponseResource(reply,{request,promptVersion}),/Invalid registered prompt definition fields/);
});

test('image policy excludes historical and referenced pictures', async () => {
  const part = {type:'input_image',detail:'auto',file_id:'file_a'};
  const prior = {id:'msg_a',role:'user',type:'message',status:'completed',content:[part]};
  const user = {role:'user',content:[part]};
  const enabled = {context_compression:'enabled'}, disabled = {context_compression:'disabled'};
  for (const [fields,toolHistory,echo] of [
    [{input:[{type:'item_reference',id:'msg_a'},user]}, {referenced_items:[prior]}, {}],
    [{input:[user],previous_response_id:'resp_prior'},
      {inherited:{previous_response_id:'resp_prior',items:[prior]}},{previous_response_id:'resp_prior'}],
  ]) {
    const options = {request:{...fields,image:{}},toolHistory};
    const reply = {...echo,object:'response',id:'resp_a',status:'completed',output:[],image:disabled};
    assert.equal(readResponseResource(reply,options),reply);
    assert.throws(() => readResponseResource({...reply,image:enabled},options),/image/);
  }
  const first = {type:'response.created',response:{id:'resp_a',object:'response',status:'in_progress'}};
  const last = {type:'response.completed',response:{id:'resp_a',object:'response',status:'completed',output:[],image:disabled}};
  assert.equal(await readResponseTerminal([first,last],{request:{image:disabled}}),last.response);
  first.response.image = enabled;
  await assert.rejects(readResponseTerminal([first,last],{retrieveStored:()=>assert.fail('unexpected GET')}),/image/);
});

test('image policy survives sparse progress and a checkpoint', async () => {
  const auth = {scope:'image-scope',key:Buffer.alloc(32,'q')};
  const enabled = {context_compression:'enabled'}, disabled = {context_compression:'disabled'};
  const cursor = new ResponseStreamCursor();
  const entry = {id:'resp_a',image:enabled};
  const first = {type:'response.created',response:entry,sequence_number:0};
  const second = {type:'response.in_progress',response:{id:'resp_a'},sequence_number:1};
  const last = {type:'response.completed',response:{...entry,object:'response',status:'completed',output:[]},sequence_number:2};
  await assert.rejects(readResponseTerminal([first,second],{cursor}),/before a terminal/);
  const token = cursor.checkpoint(auth);
  assert.ok(token.startsWith('q4t_rc4.') && token.length <= 512);
  for (const saved of [cursor,ResponseStreamCursor.fromCheckpoint(token,{responseId:'resp_a',...auth})]) {
    for (const echo of [disabled,undefined]) {
      const response = {...last.response,image:echo};
      if (!echo) delete response.image;
      await assert.rejects(readResponseTerminal([{...last,response}],{cursor:saved}),/image/);
      assert.equal(saved.checkpoint(auth),token);
    }
    assert.equal(await readResponseTerminal([last],{cursor:saved}),last.response);
  }
  const fresh = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal([{...first,response:{...entry,image:disabled}}],
    {cursor:fresh,request:{image:enabled},retrieveStored(){assert.fail('unexpected GET');}}),/image/);
  assert.equal(fresh.response_id,null);
});

test('retained tool media before delivery and recovery', async () => {
  const image = {type:'input_image',detail:'auto',file_id:'file_a'};
  const file = {type:'input_file',file_data:'YQ=='};
  const shot = {type:'computer_screenshot'};
  const client = new Proxy({}, {get(){throw Error('unexpected SDK access');}});
  for (const where of ['reference','previous_response_id','conversation','sealed']) {
    const request = {input:'query',tools:[],background:true};
    const reply = {object:'response',id:'resp_a',status:'completed',output:[],background:true};
    const result = {id:'out_a',call_id:'old'};
    let toolHistory;
    if (where === 'reference') {
      request.input = [{type:'item_reference',id:result.id}];
      toolHistory = {referenced_items:[result]};
    } else if (where === 'sealed') {
      const seal = 'q4tc1:cmp_a:q4t1:fixture';
      request.input = [{type:'compaction',id:'cmp_a',encrypted_content:seal}];
      toolHistory = {sealed_prefix:{encrypted_content:seal,items:[result]}};
    } else {
      request[where] = 'prior';
      reply[where] = where === 'conversation' ? {id:'prior'} : 'prior';
      toolHistory = {inherited:{[where]:'prior',items:[result]}};
    }
    for (const kind of ['function_call_output','custom_tool_call_output','computer_call_output']) {
      result.type = kind;
      if (where === 'conversation' && kind === 'custom_tool_call_output') delete result.status;
      else result.status = 'completed';
      let valid, broken;
      if (kind === 'computer_call_output') {
        valid = [shot,{...shot,file_id:'file_a'},{...shot,image_url:'AQ=='}];
        broken = [{...shot,file_id:'file_a',image_url:'AQ=='},{...shot,image_url:null},
          {...shot,image_url:'AB=='},{...shot,file_id:'a/b'}];
      } else {
        valid = [[image,file],[], '{"type":"input_image","image_url":null}'];
        broken = [[{...image,image_url:'AQ=='}],[{...image,file_id:null,image_url:null}],
          [image,{...file,file_id:'file_a'}],[{...image,detail:null}],[null],null];
        (kind === 'function_call_output' ? valid : broken).push(
          [{type:'input_image',file_id:'file_a'},{...file,filename:null}]);
      }
      for (const value of valid) {
        result.output = value;
        assert.equal(readResponseResource(reply,{request,toolHistory}),reply);
      }
      for (const value of broken) {
        result.output = value;
        const original = structuredClone({request,toolHistory});
        assert.throws(() => responseClientCalls(reply,{request,toolHistory}),ResponseStreamProtocolError);
        for (const beta of [false,true]) {
          const opts = {responseId:reply.id,beta,toolHistory};
          await assert.rejects(retrieveStoredResponse(client,request,opts),ResponseStreamProtocolError);
          await assert.rejects(cancelBackgroundResponse(client,request,opts),ResponseStreamProtocolError);
          const cursor = new ResponseStreamCursor(reply.id,2);
          await assert.rejects(resumeStoredResponse(client,{...request,stream:true},{cursor,beta,toolHistory}),
            error => error instanceof ResponseStreamProtocolError && /tool result/.test(error.message));
          assert.deepEqual([cursor.sequence_number,cursor.terminal],[2,false]);
        }
        assert.deepEqual({request,toolHistory},original);
      }
    }
  }
  for (const output of [shot,{...shot,image_url:'AB=='},{...shot,file_id:'a',image_url:'AQ=='}]) {
    const result = {type:'computer_call_output',call_id:'old',id:'out_a',output};
    await assert.rejects(retrieveStoredResponse(client,{input:[result]},{responseId:'resp_a'}),/screenshot/);
  }
});

test('final result event requires output before EOF lookup', async () => {
  for (const type of ['function_call_output','custom_tool_call_output','computer_call_output']) {
    for (const [suffix,status] of [['added','completed'],['done','completed'],['done',null]]) {
      const item = {type,call_id:'old',id:'out'};
      if (status) item.status = status;
      const event = {type:'response.output_item.'+suffix,output_index:0,item,sequence_number:3};
      const cursor = new ResponseStreamCursor('resp_a',2);
      let reads = 0;
      await assert.rejects(readResponseTerminal([event], {cursor,request:{input:'go',stream:true},
        retrieveStored:() => { reads++; }}),
        e => e instanceof ResponseStreamProtocolError && /Missing tool result output/.test(e.message));
      assert.deepEqual([cursor.sequence_number,cursor.terminal,reads],[2,false,0]);
    }
    const item = {type,call_id:'old',id:'out',status:'in_progress'};
    const pending = {type:'response.output_item.added',output_index:0,item,sequence_number:3};
    const cursor = new ResponseStreamCursor('resp_a',2);
    let reads = 0;
    await assert.rejects(readResponseTerminal([pending], {cursor,request:{input:'go',stream:true},
      retrieveStored:() => { reads++; throw Error('pending lookup'); }}), /pending lookup/);
    assert.deepEqual([cursor.sequence_number,cursor.terminal,reads],[2,false,1]);
  }
});

test('result event media before EOF lookup', async () => {
  const image = {type:'input_image',detail:'low',image_url:'AQ==',file_id:'a'};
  const shot = {type:'computer_screenshot'};
  const field = 'computer_call_output.output.image_url';
  for (const [type,output,retrievalInclude] of [
    ['function_call_output',[image],[]], ['custom_tool_call_output',[image],[]],
    ['computer_call_output',{...shot,file_id:'a',image_url:'AQ=='},[field]],
    ['computer_call_output',{...shot,image_url:'AQ=='},[]], ['computer_call_output',shot,[field]],
  ]) {
    const item = {type,call_id:'old',id:'out',status:'completed',output};
    for (const suffix of ['added','done']) {
      const event = {type:'response.output_item.'+suffix,output_index:0,item,sequence_number:3};
      const cursor = new ResponseStreamCursor('resp_a',2);
      let reads = 0;
      await assert.rejects(readResponseTerminal([event], {cursor,request:{input:'go',stream:true},
        retrievalInclude,retrieveStored:() => { reads++; }}), /tool result/);
      assert.deepEqual([cursor.sequence_number,cursor.terminal,reads],[2,false,0]);
    }
  }
});

test('terminal tool media before dispatch', async () => {
  const tool = {type:'function_call',id:'fc_a',call_id:'new',name:'read',arguments:'{}',status:'completed'};
  const request = {input:'q',tools:[{type:'function',name:'read'}],previous_response_id:'prev'};
  for (const type of ['function_call_output','custom_tool_call_output']) {
    for (const status of ['completed','failed','incomplete','cancelled']) {
      const image = {type:'input_image',detail:'auto',file_id:'file_a'};
      const row = {type,id:'out_a',call_id:'old',status:'completed',output:[image]};
      const reply = {object:'response',id:'resp_a',status,previous_response_id:'prev',
        output:status === 'completed' ? [row,tool] : [row]};
      if (status === 'completed') assert.deepEqual(responseClientCalls(reply,{request}),[tool]);
      else assert.equal(readResponseResource(reply,{request}),reply);
      for (const bad of [{...image,image_url:'AQ=='},{...image,file_id:null,image_url:null},
        {type:'input_file',file_id:'file_a',file_data:'YQ=='}]) {
        row.output = [bad];
        assert.throws(() => readResponseResource(reply,{request}),/tool result/);
        if (status === 'completed') {
          const cursor = new ResponseStreamCursor('resp_a',2);
          const event = {type:'response.completed',response:reply,sequence_number:3};
          await assert.rejects(readResponseTerminal([event],{request:{...request,stream:true},cursor}),/tool result/);
          assert.deepEqual([cursor.sequence_number,cursor.terminal],[2,false]);
        }
      }
    }
  }
});

test('submitted tool media must have one real source before delivery or SDK access', async () => {
  const reply = {id:'resp_a', object:'response', status:'completed', output:[],
    previous_response_id:'resp_prev', background:true, tools:[]};
  const image = {type:'input_image',detail:'low',file_id:'file_a'};
  const file = {type:'input_file',file_data:'YQ=='};
  for (const type of ['function_call_output','custom_tool_call_output']) {
    const result = {type, call_id:'c'};
    const request = {previous_response_id:'resp_prev',tools:[],background:true,input:[result]};
    for (const output of ['{"type":"input_image","image_url":null}', [image,file], []]) {
      result.output = output;
      assert.equal(readResponseResource(reply,{request}),reply);
    }
    const optional = [{type:'input_image',file_id:'file_a'},
      {...file,filename:null,file_url:null},{type:'input_text',text:'ok',prompt_cache_breakpoint:null}];
    const invalid = [[{...image,detail:null}],[{...image,file_id:null}],[{...image,image_url:'AQ=='}],
      [{...file,file_id:'f'}],[{...file,file_data:null}],[{...file,detail:null}],
      [image,{...image,file_id:null,image_url:'AB=='}], null];
    if (type === 'function_call_output') {
      result.output = optional;
      assert.equal(readResponseResource(reply,{request}),reply);
    } else invalid.push(...optional.map(part => [part]));
    for (const output of invalid) {
      result.output = output;
      const before = structuredClone(request);
      for (const read of [readResponseResource,responseClientCalls])
        assert.throws(() => read(reply,{request}),ResponseStreamProtocolError);
      const client = new Proxy({}, {get(){throw Error('unexpected SDK access');}});
      for (const beta of [false,true]) {
        const opts = {responseId:reply.id,beta};
        await assert.rejects(retrieveStoredResponse(client,request,opts),ResponseStreamProtocolError);
        await assert.rejects(cancelBackgroundResponse(client,request,opts),ResponseStreamProtocolError);
        const cursor = new ResponseStreamCursor(reply.id,2);
        await assert.rejects(resumeStoredResponse(client,{...request,stream:true},{cursor,beta}),
          error => error instanceof ResponseStreamProtocolError && /Invalid tool result content/.test(error.message));
        assert.deepEqual([cursor.sequence_number,cursor.terminal],[2,false]);
      }
      assert.deepEqual(request,before);
    }
  }
});

test('function result parts follow the submission route and retain nulls', () => {
  const conversation = {id:'conv_x'};
  const request = {conversation,input:'go',tools:[{type:'function',name:'read'},{type:'custom',name:'show',async:true}]};
  const toolHistory = {inherited:{conversation:'conv_x',items:[]}};
  const options = {request, responseId:'r', toolHistory};
  const direct = {...options, conversationId:'conv_x'};
  const fn = {type:'function_call',id:'f',call_id:'one',name:'read',arguments:'{}'};
  const custom = {type:'custom_tool_call',id:'c',call_id:'two',name:'show',input:'p',async:true};
  const resource = {id:'r',object:'response',status:'completed',conversation,output:[fn,custom]};
  const parts = [{type:'input_image',image_url:'https://example.org/p'},
    {type:'input_file',file_data:'YQ==',filename:null,file_url:null},
    {type:'input_text',text:'a',prompt_cache_breakpoint:null}];
  const results = new Map([['one',parts]]);
  const items = responseToolOutputs(resource,results,options);
  assert.deepEqual(items,[{type:'function_call_output',call_id:'one',output:parts}]);
  const body = {conversation:'conv_x',input:items};
  assert.deepEqual(verifiedResponseToolSubmission(resource,results,body,options), body);
  assert.throws(() => verifiedResponseToolSubmission(resource,results,{items},direct),ResponseStreamProtocolError);
  assert.throws(() => responseToolOutputs(resource,results,direct),ResponseStreamProtocolError);
  const plain = new Map([['one','ok']]);
  assert.throws(() => responseToolOutputs(resource,plain,{...direct,conversationId:'other'}),ResponseStreamProtocolError);
  assert.equal(responseToolOutputs(resource,plain,direct)[0].output,'ok');
  for (const part of parts) {
    assert.throws(() => responseToolOutputs(resource,new Map([...plain,['two',[part]]]),options),
      ResponseStreamProtocolError);
  }
  delete items[0].output[1].file_url;
  assert.throws(() => verifiedResponseToolSubmission(resource,results,body,options),ResponseStreamProtocolError);
  assert.ok(Object.hasOwn(parts[1],'file_url'));
  const image = {type:'input_image',file_id:'x'};
  for (const bad of [{...image,detail:null},{...image,image_url:'AQ=='},{...image,file_id:null},
    {type:'input_file',filename:null,file_data:null},{...image,filename:null},
    {type:'input_file',file_id:'x',file_url:null,file_data:'YQ=='}]) {
    assert.throws(() => responseToolOutputs(resource,new Map([['one',[image,bad]]]),options),
      ResponseStreamProtocolError);
  }
});

test('tool outputs limit only a direct append to twenty', () => {
  const conversation = {id:'conv_x'};
  const request = {conversation,input:'go',tools:[{type:'function',name:'read'}]};
  const toolHistory = {inherited:{conversation:'conv_x',items:[]}};
  const options = {request,responseId:'r',toolHistory};
  const direct = {...options,conversationId:'conv_x'};
  const resource = {id:'r',object:'response',status:'completed',conversation,output:[]};
  const results = new Map();
  for (let i=0; i<21; i++) {
    const key = 'c'+i;
    resource.output.push({type:'function_call',id:'f'+i,call_id:key,name:'read',arguments:'{}'});
    results.set(key,String(i));
    if (i===19) assert.equal(responseToolOutputs(resource,results,direct).length,20);
  }
  assert.equal(responseToolOutputs(resource,results,options).length,21);
  assert.throws(() => responseToolOutputs(resource,results,direct),ResponseStreamProtocolError);
});

test('tool outputs retain call order, typed strings and async acknowledgements', () => {
  const request = {input:'go', tools:[{type:'function',name:'read',output_schema:{type:'integer'}},
    {type:'namespace',name:'docs',tools:[{type:'custom',name:'read',async:true}]}]};
  const fn = {type:'function_call',id:'f',call_id:'one',name:'read',arguments:'{}'};
  const custom = {type:'custom_tool_call',id:'c',call_id:'two',name:'read',namespace:'docs',input:'page',async:true};
  const resource = {id:'r',object:'response',status:'completed',output:[fn,custom]};
  const build = (results, confirmedCallIds) => responseToolOutputs(resource, new Map(Object.entries(results)),
    {request,responseId:'r',confirmedCallIds});
  const one = {type:'function_call_output',call_id:'one',output:' 1.0 '};
  const two = {type:'custom_tool_call_output',call_id:'two',output:'page'};
  assert.deepEqual(build({two:'page',one:' 1.0 '}), [one,two]);
  assert.deepEqual(build({one:' 1.0 '}), [one]);
  assert.deepEqual(build({two:'page'}, ['one']), [two]);
  for (const results of [{},{two:'page'},{one:'1', f:'x'},{one:true},{one:'1.00000000000000001'},
    {one:'false'},{one:'{}{}'}]) assert.throws(() => build(results), ResponseStreamProtocolError);
  for (const ids of [['one'],['two','two'],['x']]) assert.throws(() => build({one:'1'},ids), ResponseStreamProtocolError);
  const parts = [{type:'input_image',detail:'auto',file_id:'file_1'},
    {type:'input_file',file_id:'file_2'},{type:'input_text',text:'✓'}];
  const [item] = build({one:parts});
  parts[0].image_url = 'https://example.org/second';
  assert.ok(!Object.hasOwn(item.output[0],'image_url'));
  for (const value of [parts,[{type:'input_video_frames'}],[{type:'input_file'}],'\ud800',Array(1)]) {
    assert.throws(() => build({one:value}), ResponseStreamProtocolError);
  }
  for (const change of [{id:'other'},{status:'incomplete'},{output:[]}]) {
    assert.throws(() => responseToolOutputs({...resource,...change}, new Map([['one','1']]),
      {request,responseId:'r'}), ResponseStreamProtocolError);
  }
  delete request.tools;
  request.previous_response_id = resource.previous_response_id = 'prior';
  assert.throws(() => build({one:'1'}), /original tool declaration/);
});

test('confirmed write belongs to a conversation, never a sibling response', () => {
  const request = {input:'go',tools:[{type:'function',name:'read'},{type:'custom',name:'page',async:true}]};
  const fn = {type:'function_call',id:'f',call_id:'one',name:'read',arguments:'{}'};
  const custom = {type:'custom_tool_call',id:'c',call_id:'two',name:'page',input:'doc',async:true};
  const resource = {id:'r',object:'response',status:'completed',output:[fn,custom]};
  const opts = {request,responseId:'r'};
  const [one,two] = responseToolOutputs(resource,new Map([['one','1'],['two','page']]),opts);
  const check = (body,output,confirmed,extra) => verifiedResponseToolSubmission(resource,
    new Map([[output.call_id,output.output]]),body,{...opts,confirmedCallIds:[confirmed],...extra});
  assert.throws(() => check({previous_response_id:'r',input:[two]},two,'one'), /synchronous/);
  const parent = {previous_response_id:'r',input:[one]};
  assert.deepEqual(check(parent,one,'two'),parent);
  request.conversation = resource.conversation = {id:'c'};
  opts.toolHistory = {inherited:{conversation:'c',items:[]}};
  const body = {conversation:'c',input:[two]}, append = {items:[two]};
  assert.deepEqual(check(body,two,'one'),body);
  assert.deepEqual(check(append,two,'one',{conversationId:'c'}),append);
});

test('tool submissions bind optional fields without rewriting feedback', () => {
  const request = {input:'go',tools:[{type:'function',name:'read',output_schema:{type:'integer'}},
    {type:'namespace',name:'docs',tools:[{type:'custom',name:'read',async:true}]}]};
  const resource = {id:'r',object:'response',status:'completed',output:[
    {type:'function_call',id:'f',call_id:'one',name:'read',arguments:'{}'},
    {type:'custom_tool_call',id:'c',call_id:'two',namespace:'docs',name:'read',input:'page',async:true}]};
  const results = new Map([['one',' 1 '],['two','denied']]);
  const opts = {request,responseId:'r'};
  const [one,two] = responseToolOutputs(resource,results,opts);
  const check = (fn, custom) => {
    const body = {input:[custom,fn],previous_response_id:'r'};
    const saved = verifiedResponseToolSubmission(resource,results,body,opts);
    assert.deepEqual(saved,body);
    return saved;
  };
  for (const status of [null,'completed','in_progress','incomplete']) {
    const direct = {...one,caller:{type:'direct'},namespace:null,name:'read',id:null,status};
    const checked = check(direct,{...two,caller:null});
    checked.input[1].caller.type = 'program';
    assert.deepEqual(direct.caller,{type:'direct'});
  }
  check({...one,caller:null,name:null},{...two,caller:{type:'direct'}});
  for (const change of [{name:'other'},{namespace:'docs'},{status:'failed'},{status:false},{status:[]},
      {id:'existing'},{extra:null},{caller:{type:'direct',caller_id:null}},{call_id:null},
      {caller:{type:'program',caller_id:'p'}},{output:'1'}])
    assert.throws(() => check({...one,...change},two),ResponseStreamProtocolError);
  for (const change of [{status:null},{name:'read'},{namespace:'docs'},{id:null},{caller:{}},{output:'granted'}])
    assert.throws(() => check(one,{...two,...change}),ResponseStreamProtocolError);
});

test('implicit targets need exactly one candidate at that position', () => {
  const request = { input:'go', tools:[{type:'function',name:'read'}] };
  const call = key => ({type:'function_call',id:'i'+key,call_id:key,name:'read',arguments:'{}'});
  const resource = { id:'r',object:'response',status:'completed',output:[call('one'),call('two')] };
  const results = new Map([['one','1'],['two','1']]);
  const targets = {call_ids:['one','two']};
  const partial = {type:'function_call_output',output:'1'};
  const [one,two] = responseToolOutputs(resource,results,{request,responseId:'r'});
  const check = (input, submissionTargets=targets) => verifiedResponseToolSubmission(resource,results,
    {input,previous_response_id:'r'}, {request,responseId:'r',submissionTargets});
  for (const last of [partial,{...partial,call_id:null,name:'read',namespace:''}]) {
    assert.deepEqual(check([one,last]).input,[one,last]);
  }
  assert.throws(() => check([partial,two]),ResponseStreamProtocolError);
  for (const bad of [null,{}, {call_ids:['two','one']},{call_ids:['one','one']},
    {...targets,extra:true},{...targets,stored_items:[]}]) {
    assert.throws(() => check([one,partial],bad),ResponseStreamProtocolError);
  }
  for (const bad of [{namespace:'docs'},{name:'other'},{caller:{type:'program',caller_id:'wrong'}},
    {output:'2'},{type:'custom_tool_call_output'}]) {
    assert.throws(() => check([one,{...partial,...bad}]),ResponseStreamProtocolError);
  }
  request.previous_response_id = resource.previous_response_id = 'r0';
  assert.throws(() => check([one,partial]),ResponseStreamProtocolError);
  delete request.previous_response_id;
  delete request.input;
  for (const fields of [{},{instructions:null},{input:null,instructions:null}]) {
    Object.assign(request,fields);
    assert.throws(() => check([one,partial]),ResponseStreamProtocolError);
  }
});

test('implicit targets distinguish previous history from returned items', () => {
  const request = {input:'go',conversation:'conv',tools:[{type:'function',name:'read'}]};
  const call = {type:'function_call',id:'f',call_id:'one',name:'read',arguments:'{}'};
  const resource = {id:'r',object:'response',status:'completed',conversation:{id:'conv'},output:[call]};
  const prior = [{...call,id:'fc2',call_id:'old',namespace:'other'}];
  const toolHistory = {inherited:{conversation:'conv',items:prior}};
  const partial = {type:'function_call_output',output:'1'};
  const actual = {...partial,call_id:'one',status:'completed',id:'saved'};
  const targets = {call_ids:['one'],resolved_items:[actual]};
  const check = (row,submissionTargets=targets,append=true) => verifiedResponseToolSubmission(resource,
    new Map([['one','1']]),append ? {items:[row]} : {conversation:'conv',input:[row]},
    {request,responseId:'r',toolHistory,conversationId:append ? 'conv' : undefined,submissionTargets});
  assert.throws(() => check(partial),ResponseStreamProtocolError);
  delete request.input;
  request.instructions = resource.instructions = 'go';
  assert.throws(() => check(partial),/Unproven pending/);
  const scoped = {...partial,namespace:''};
  assert.deepEqual(check(scoped,{...targets,resolved_items:[{...actual,namespace:''}]}).items,[scoped]);
  prior.push({...partial,call_id:'old'});
  assert.deepEqual(check(partial).items,[partial]);
  assert.deepEqual(check(partial,targets,false).input,[partial]);
  for (const resolved_items of [null,[],[{...actual,call_id:'old'}],[{...actual,output:'2'}],
    [{...actual,id:'f'}],[{...actual,id:'fc2'}],
    [{...actual,id:null}],[{...actual,extra:true}]]) {
    assert.throws(() => check(partial,{...targets,resolved_items}),ResponseStreamProtocolError);
  }
  assert.throws(() => check(partial,{call_ids:['one']}),ResponseStreamProtocolError);
  prior[1].call_id = 'another';
  assert.throws(() => check(partial),ResponseStreamProtocolError);
});

test('implicit targets only restore trusted item identities', () => {
  const request = {input:'go',tools:[{type:'function',name:'read'},{type:'custom',name:'lookup'}]};
  const resource = {id:'r',object:'response',status:'completed',output:[
    {type:'function_call',id:'f',call_id:'one',name:'read',arguments:'{}'},
    {type:'custom_tool_call',id:'c',call_id:'two',name:'lookup',input:'page'}]};
  const results = new Map([['one','1'],['two','text']]);
  const [one,two] = responseToolOutputs(resource,results,{request,responseId:'r'});
  const saved = [{...two,id:'c2',status:'completed'},{...one,id:'f2',status:'completed'}];
  const targets = {call_ids:['two','one'],stored_items:saved};
  const refs = [{id:'c2',type:'item_reference'},{id:'f2'}];
  const check = (input,submissionTargets=targets) => verifiedResponseToolSubmission(resource,
    results,{input,previous_response_id:'r'},{request,responseId:'r',submissionTargets});
  assert.deepEqual(check(refs).input,refs);
  const inline = [refs[0],{...one,id:'f2',call_id:null}];
  assert.deepEqual(check(inline).input,inline);
  assert.equal(saved[1].call_id,'one');
  assert.throws(() => check([refs[0],{id:'f'}],{...targets,stored_items:[saved[0],{...saved[1],id:'f'}]}),
    ResponseStreamProtocolError);
  const sameName = [refs[0],{id:'one'}];
  assert.deepEqual(check(sameName,{...targets,stored_items:[saved[0],{...saved[1],id:'one'}]}).input,sameName);
  for (const [input, proof] of [[refs,{call_ids:['two','one']}], [[...refs].reverse(),targets],
    [refs,{...targets,stored_items:[saved[0],{...saved[1],output:'2'}]}],
    [refs,{...targets,resolved_items:[saved[0],{...saved[1],status:'incomplete'}]}],
    [[refs[0],{...inline[1],output:'2'}],targets]]) {
    assert.throws(() => check(input,proof),ResponseStreamProtocolError);
  }
});

test('partial append leaves other synchronous calls pending and follow-ups strict', () => {
  const request = {input:'go',conversation:'conv',tools:[{type:'function',name:'read',output_schema:{type:'integer'}}]};
  const resource = {id:'r',object:'response',status:'completed',conversation:{id:'conv'},
    output:['one','two'].map(call_id => ({type:'function_call',id:'f_'+call_id,call_id,name:'read',arguments:'{}'}))};
  const opts = {request,responseId:'r',toolHistory:{inherited:{conversation:'conv',items:[]}}};
  const values = new Map([['one','1']]);
  const item = {type:'function_call_output',call_id:'one',output:'1'};
  const body = {items:[item]};
  for (const partialAppend of [false,null,1,'yes']) {
    const append = {...opts,conversationId:'conv',partialAppend};
    assert.throws(() => responseToolOutputs(resource,values,append),ResponseStreamProtocolError);
    assert.throws(() => verifiedResponseToolSubmission(resource,values,body,append),ResponseStreamProtocolError);
  }
  const partial = {...opts,conversationId:'conv',partialAppend:true};
  assert.deepEqual(responseToolOutputs(resource,values,partial),[item]);
  assert.deepEqual(verifiedResponseToolSubmission(resource,values,body,partial),body);
  assert.throws(() => responseToolOutputs(resource,new Map([['one','false']]),partial),ResponseStreamProtocolError);
  const submissionTargets = {call_ids:['one'],resolved_items:[{...item,id:'saved',status:'completed'}]};
  const implicit = {items:[{type:item.type,output:'1'}]};
  assert.throws(() => verifiedResponseToolSubmission(resource,values,implicit,{...partial,submissionTargets}),
    ResponseStreamProtocolError);
  for (const options of [opts,{...opts,partialAppend:true}]) {
    assert.throws(() => responseToolOutputs(resource,values,options),ResponseStreamProtocolError);
    for (const target of [{previous_response_id:'r'},{conversation:'conv'}]) {
      assert.throws(() => verifiedResponseToolSubmission(resource,values,{...target,input:[item]},options),
        ResponseStreamProtocolError);
    }
  }
  assert.throws(() => responseToolOutputs(resource,new Map([['one','1'],['two','2']]),
    {...opts,partialAppend:true}),ResponseStreamProtocolError);
  assert.deepEqual(responseToolOutputs(resource,new Map([['two','2']]),{...opts,confirmedCallIds:['one']}),
    [{...item,call_id:'two',output:'2'}]);
  for (const key of ['partial_append','partialAppend','confirmed_appends','confirmedAppends',
    'confirmed_call_ids','confirmedCallIds']) {
    const follow = {conversation:'conv',input:[item,{...item,call_id:'two',output:'2'}],[key]:true};
    assert.throws(() => verifiedResponseToolSubmission(resource,new Map([['one','1'],['two','2']]),follow,opts),
      ResponseStreamProtocolError);
  }
});

test('confirmed async results change only a mutable conversation', () => {
  const request = {input:'go',tools:[{type:'function',name:'read',async:true}]};
  const output = ['one','two'].map(call_id => ({type:'function_call',id:'i'+call_id,
    name:'read',call_id,arguments:'{}',async:true}));
  const resource = {object:'response',id:'r',status:'completed',output};
  const row = {type:'function_call_output',output:'2'};
  const parent = {previous_response_id:'r',input:[row]};
  const options = {request,responseId:'r',submissionTargets:{call_ids:['two']}};
  const check = (body,confirmedCallIds) => verifiedResponseToolSubmission(resource,new Map([['two','2']]),
    body,{...options,confirmedCallIds});
  for (const confirmed of [[],['one']]) {
    assert.throws(() => check(parent,confirmed),ResponseStreamProtocolError);
  }
  request.conversation = resource.conversation = {id:'conv'};
  options.conversationId = 'conv';
  options.toolHistory = {inherited:{conversation:'conv',items:[]}};
  options.submissionTargets.resolved_items = [{...row,id:'result',status:'completed',call_id:'two'}];
  const append = {items:[row]};
  assert.throws(() => check(append,[]),ResponseStreamProtocolError);
  assert.deepEqual(check(append,['one']),append);
});

test('implicit targets check the destination page', () => {
  const request = {input:'go',conversation:'conv',tools:[{type:'function',name:'read'},{type:'custom',name:'lookup'}]};
  const resource = {id:'r',object:'response',status:'completed',conversation:{id:'conv'},output:[
    {type:'function_call',id:'f',call_id:'one',name:'read',arguments:'{}'},
    {type:'custom_tool_call',id:'c',call_id:'two',name:'lookup',input:'page'}]};
  const parts = [{type:'input_image',image_url:'https://example.org/one'}];
  const results = new Map([['one',parts],['two','page']]);
  const rows = [{type:'function_call_output',output:parts},
    {type:'custom_tool_call_output',call_id:'two',output:'page'}];
  const saved = [{...rows[0],id:'a',call_id:'one',status:'completed'},{...rows[1],id:'b',status:'completed'}];
  const options = {request,responseId:'r',toolHistory:{inherited:{conversation:'conv',items:[]}},
    submissionTargets:{call_ids:['one','two'],resolved_items:saved}};
  let body = {input:rows,conversation:'conv'};
  const check = () => verifiedResponseToolSubmission(resource,results,body,options);
  assert.deepEqual(check(),body);
  delete saved[1].status;
  assert.throws(check,ResponseStreamProtocolError);
  options.conversationId = 'conv';
  body = {items:rows};
  assert.throws(check,ResponseStreamProtocolError);
  parts[0].detail = 'auto';
  assert.deepEqual(check(),body);
  saved[1].status = 'completed';
  assert.throws(check,ResponseStreamProtocolError);
});

test('tool submissions match saved calls in the actual write order', () => {
  const request = { input:'go', tools:[{ type:'function', name:'read' }] };
  const call = id => ({ type:'function_call', id:'item_'+id, call_id:id, name:'read', arguments:'{}' });
  const resource = { id:'r', object:'response', status:'completed', output:[call('one'),call('two')] };
  const results = new Map([['one',' 1 '],['two',[{type:'input_file',file_id:'file_v'}]]]);
  const opts = { request, responseId:'r' };
  const [one,two] = responseToolOutputs(resource, results, opts);
  const check = (body, options) => verifiedResponseToolSubmission(resource,results,body,{ ...opts,...options });
  const body = { input:[two,one], previous_response_id:'r', stream:true };
  const saved = check(body);
  assert.deepEqual(saved,body);
  saved.input[0].output[0].file_id = 'other';
  assert.equal(two.output[0].file_id,'file_v');
  for (const change of [
    {previous_response_id:'other'}, {conversation:'c'}, {store:false}, {input:[two]}, {input:[one,one]},
    {input:[two,{...one,output:'1'}]}, {input:[one,{...two,type:'custom_tool_call_output'}]},
    {input:[one,{...two,caller:{type:'program',caller_id:'p'}}]}, {q4t_replay_only:true}
  ]) assert.throws(() => check({...body,...change}),ResponseStreamProtocolError);
  const append = {items:body.input};
  assert.throws(() => check(append,{conversationId:'c'}),ResponseStreamProtocolError);
  request.conversation = resource.conversation = { id:'c' };
  const toolHistory = { inherited:{conversation:'c',items:[]} };
  assert.deepEqual(check(append,{conversationId:'c',toolHistory}),append);
  assert.throws(() => check(append,{conversationId:'other',toolHistory}),ResponseStreamProtocolError);
  assert.throws(() => check(body,{conversationId:'c',toolHistory}),ResponseStreamProtocolError);
  const follow = {input:body.input,conversation:'c'};
  assert.deepEqual(check(follow,{toolHistory}),follow);
  const exact = {...follow,conversation:{id:'c'}};
  assert.deepEqual(check(exact,{toolHistory}),exact);
  const extra = {id:'c',previous_response_id:'resp_other'};
  assert.throws(() => check({...follow,conversation:extra},{toolHistory}),ResponseStreamProtocolError);
  request.conversation = extra;
  assert.throws(() => check(append,{conversationId:'c',toolHistory}),ResponseStreamProtocolError);
  assert.throws(() => check(body,{toolHistory}),ResponseStreamProtocolError);
});

test('tool outputs bind inherited replacements to the original history', () => {
  const fn = {type:'function_call',id:'f',call_id:'one',name:'read',arguments:'{}'};
  const tool = {type:'function',name:'read',output_schema:{type:'integer'}};
  const changed = {type:'additional_tools',role:'developer',tools:[{...tool,output_schema:{type:'boolean'}}]};
  for (const key of ['conversation','previous_response_id']) {
    const request = {input:'go',tools:[tool],[key]:'old'};
    const resource = {id:'r',object:'response',status:'completed',output:[fn],
      [key]:key === 'conversation' ? {id:'old'} : 'old'};
    const build = (value,toolHistory) => responseToolOutputs(resource,new Map([['one',value]]),
      {request,responseId:'r',toolHistory});
    const prefix = {inherited:{[key]:'old',items:[changed]}};
    assert.equal(build('true',prefix)[0].output,'true');
    delete request.input;
    request.instructions = resource.instructions = 'Read';
    assert.equal(build('true',prefix)[0].output,'true');
    assert.ok(!Object.hasOwn(request,'input'));
    request.input = null;
    assert.throws(() => build('true',prefix), ResponseStreamProtocolError);
    request.input = 'go';
    for (const history of [undefined,prefix,{inherited:{[key]:'other',items:[]}}]) {
      assert.throws(() => build('1',history), ResponseStreamProtocolError);
    }
    prefix.inherited.items = [];
    assert.equal(build('1',prefix)[0].output,'1');
    request.input = [changed];
    assert.equal(build('true')[0].output,'true');
  }
});

test('tool outputs bind only open children from the original program', () => {
  const request = {input:'go',tools:[{type:'programmatic_tool_calling'},
    {type:'function',name:'read',allowed_callers:['programmatic'],output_schema:{type:'boolean'}}]};
  const program = {type:'program',id:'p',call_id:'parent',code:'text(42)',fingerprint:'seal'};
  const caller = {type:'program',caller_id:'parent'};
  const child = {type:'function_call',id:'f',call_id:'c',arguments:'{}',name:'read',caller};
  const resource = {id:'r',object:'response',status:'completed',output:[program,child]};
  const build = value => responseToolOutputs(resource, new Map([['c', value]]), {request,responseId:'r'});
  assert.deepEqual(build('true'), [{type:'function_call_output',call_id:'c',caller,output:'true'}]);
  request.tools.push({type:'mcp',server_label:'read',server_url:'https://example.org',allowed_callers:['programmatic']});
  assert.deepEqual(build('true')[0].caller,caller);
  assert.throws(() => build('1'), ResponseStreamProtocolError);
  resource.output.push({type:'program_output',id:'p2',call_id:'parent',result:'42',status:'completed'});
  assert.throws(() => build('true'), ResponseStreamProtocolError);
  request.input = [program];
  resource.output = [child];
  assert.throws(() => build('true'), /original program/);
});

test('tool outputs retain distinct contracts across deferred activation', () => {
  const tool = {type:'function',name:'read',defer_loading:true,output_schema:{type:'integer'}};
  const earlier = {type:'function',name:'read',output_schema:{type:'boolean'}};
  const request = {input:[{type:'additional_tools',role:'developer',tools:[earlier]}],
    tools:[{type:'tool_search'},{...tool}]};
  const read = {type:'function_call',id:'fc_a',call_id:'c',name:'read',arguments:'{}'};
  const search = {type:'tool_search_call',id:'ts_a',execution:'server',call_id:null,status:'completed',
    arguments:{paths:['read']}};
  const found = {type:'tool_search_output',id:'tso_a',execution:'server',call_id:null,status:'completed',tools:[tool]};
  const resource = {id:'r',object:'response',status:'completed',output:[{...read,id:'before',call_id:'prior'},search,found,read]};
  const build = (c, prior) => responseToolOutputs(resource, new Map([['c',c],['prior',prior]]), {request,responseId:'r'});
  assert.deepEqual(build('12','true').map(row => row.output), ['true','12']);
  assert.throws(() => build('true','true'), /differs from declaration/);
  assert.throws(() => build('12','12'), /differs from declaration/);
  for (const t of [earlier,tool,request.tools[1]]) t.allowed_callers = ['programmatic'];
  request.tools.push({type:'programmatic_tool_calling'});
  read.caller = {type:'program',caller_id:'parent'};
  resource.output = [search,found,{type:'program',id:'p',call_id:'parent',code:'text(42)',fingerprint:'seal'},read];
  const child = () => responseToolOutputs(resource,new Map([['c','12']]),{request,responseId:'r'});
  assert.throws(child,/original program/);
  request.parallel_tool_calls = false;
  assert.equal(child()[0].output,'12');
  request.parallel_tool_calls = true;
  earlier.output_schema = {type:'integer'};
  assert.equal(child()[0].output,'12');
});

function compactResponse() {
  return {id:'resp_window',object:'response.compaction',created_at:1,
    usage:{input_tokens:2,output_tokens:1,total_tokens:3,
      input_tokens_details:{cached_tokens:1},output_tokens_details:{reasoning_tokens:0}},
    output:[
      {type:'message',id:'user',role:'user',status:'completed',content:[{type:'input_text',text:'Read'}]},
      {type:'custom_tool_call',id:'cc',call_id:'call',name:'lookup',input:'version'},
      {type:'custom_tool_call_output',id:'result',call_id:'call',
        output:[{type:'input_file',filename:'v.txt',file_data:'data:text/plain;base64,Nzk0'}]},
      {type:'compaction',id:'cmp_one',encrypted_content:'q4tc1:cmp_one:q4t1:fixture'},
    ]};
}

function compactRequest(data, raw = JSON.stringify(data), status = 200, headers = {}) {
  const wire = new Response(raw, {status, headers:{'content-type':'application/json', ...headers}});
  return Object.assign(Promise.resolve(data), {asResponse:async () => wire});
}

test('compact agent items require the header selection and a matching result', async () => {
  const value = compactResponse();
  const [user,,,seal] = value.output;
  const call = {id:'c', type:'multi_agent_call', action:'wait_agent', call_id:'w',
    agent:{agent_name:'root'}, arguments:'{"target":"root/reader"}'};
  const child = {id:'m', type:'message', role:'assistant', status:'completed',
    agent:{agent_name:'root/reader'}, content:[{type:'output_text', text:'37', annotations:[]}]};
  const result = {id:'r', type:'multi_agent_call_output', action:'wait_agent',
    call_id:'w', output:[{type:'output_text', text:'37'}]};
  value.output = [call, user, child, result, seal];
  const options = {multiAgent:true};
  assert.deepEqual(await readCompactWindow(compactRequest(value), options), value);
  const saved = Response.json(value);
  assert.deepEqual(await inspectCompactArchive(saved, options), value);
  assert.equal(saved.bodyUsed, false);
  await assert.rejects(inspectCompactArchive(saved), ResponseStreamProtocolError);
  await assert.rejects(readCompactWindow(compactRequest(value)), ResponseStreamProtocolError);
  for (const bad of [{multiAgent:1}, {multi_agent:true}, {beta:true}, null]) {
    await assert.rejects(readCompactWindow(compactRequest(value), bad), TypeError);
  }
  for (const items of [[call], [result], [result,call], [call,{...result,action:'list_agents'}],
    [call,result,{...result,id:'dup'}], [{...call,arguments:'[]'},result],
    [{...child,role:'user'}], [call,{...result,status:'completed'}]]) {
    await assert.rejects(readCompactWindow(compactRequest({...value,output:[...items,seal]}), options),
      ResponseStreamProtocolError);
  }
});

test('compact input windows preserve the public form and reject malformed histories', async () => {
  const value = compactResponse();
  const original = structuredClone(value);
  assert.deepEqual(await readCompactWindow(compactRequest(value)), original);
  assert.deepEqual(value, original);
  const [message, call, output, marker] = value.output;
  const stored = [{...call,status:'completed'},{...output,status:'completed'}];
  const archived = {...value,output:[...stored,marker]};
  await assert.rejects(readCompactWindow(compactRequest(archived)), ResponseStreamProtocolError);
  assert.deepEqual(await inspectCompactArchive(Response.json(archived)), archived);
  for (const bad of [
    {object:'response'}, {id:'cmp_wrong'}, {created_at:-1}, {usage:null},
    {usage:{...value.usage,total_tokens:4}}, {usage:{...value.usage,output_tokens:1.5}},
    {usage:{...value.usage,input_tokens_details:{cached_tokens:2,cache_write_tokens:1}}},
    {output:[]}, {output:[call]}, {output:[{...marker,id:'cmp_other'}]},
    {output:[{...marker,encrypted_content:'q4tc1:cmp_one:q4t1:'}]},
    {output:[marker,message]}, {output:[call,stored[1],marker]}, {output:[call,call,marker]},
    {output:[call,{...output,id:call.id},marker]}, {output:[{...call,status:null},marker]},
    {output:[{...message,role:'tool'},marker]}, {output:[{...message,content:[]},marker]},
    {output:[{...call,type:'function_call',input:undefined,arguments:'{}'},marker]},
    {output:[{type:'function_call',id:'fn',name:'abc',call_id:'c',status:'completed',arguments:'[]'},marker]},
    {output:[call,{...output,output:[{...output.output[0],file_id:'extra'}]},marker]},
    {output:[{type:'mcp_call',id:'m',name:'read',arguments:'{}',server_label:'test',
      status:'failed',error:'{"type":"unknown"}'},marker]},
  ]) {
    await assert.rejects(readCompactWindow(compactRequest({...value,...bad})), ResponseStreamProtocolError);
  }
});

test('compact archives keep internal state out of public SDK replies', async () => {
  const window = compactResponse();
  const [user, call, result, marker] = window.output;
  const record = (...items) => ({...window,output:[user,...items,marker]});
  const closed = {...result,status:'completed'};
  for (const status of ['completed','incomplete','in_progress']) {
    const old = record({...call,status});
    const saved = Response.json(old);
    assert.deepEqual(await inspectCompactArchive(saved), old);
    assert.equal(saved.bodyUsed, false);
    await assert.rejects(readCompactWindow(compactRequest(old)), ResponseStreamProtocolError);
    await assert.rejects(readCompactWindow(compactRequest(record(call), JSON.stringify(old))),
      ResponseStreamProtocolError);
  }
  for (const invalid of [record({...call,status:null}), record({...call,status:'other'}),
    record(call,closed), record(closed), record({...call,status:'completed'},result)]) {
    await assert.rejects(inspectCompactArchive(Response.json(invalid)), ResponseStreamProtocolError);
  }
  const duplicate = JSON.stringify(window).replace('"usage":','"usage":{},"usage":');
  for (const bad of [window, null, Response.json(window, {status:206}),
    new Response(duplicate, {headers:{'content-type':'application/json'}})]) {
    await assert.rejects(inspectCompactArchive(bad), ResponseStreamProtocolError);
    if (bad instanceof Response) assert.equal(bad.bodyUsed, false);
  }
  const used = Response.json(window);
  await used.json();
  await assert.rejects(inspectCompactArchive(used), ResponseStreamProtocolError);
});

test('compact metadata matches message roles, local commands, discovery and image policies', async () => {
  const value = compactResponse();
  const [message, , , marker] = value.output;
  const local = {type:'local_shell_call', id:'cmd', call_id:'op', status:'completed',
    action:{type:'exec', command:['read'], env:{}}};
  const result = {type:'local_shell_call_output', id:'done', call_id:'op', output:'ok'};
  const search = {type:'tool_search_call', id:'find', execution:'client', call_id:'shared',
    arguments:{}, status:'incomplete'};
  const tool = {type:'function_call', id:'fn', status:'completed', async:true,
    call_id:'shared', name:'read', arguments:'{}'};
  const checks = [
    ['user phase', false, [{...message,phase:'commentary'}]],
    ['developer phase', false, [{...message,role:'developer',phase:'final_answer'}]],
    ['assistant phase', true, [{...message,role:'assistant',phase:'commentary'}]],
    ['null phase', true, [{...message,phase:null}]],
    ['local completed', true, [local,result]],
    ['orphan local', false, [result]],
    ['repeated local', false, [local,result,{...result,id:'again'}]],
    ['unfinished local', false, [{...local,status:'in_progress'},result]],
    ['unfinished local result', false, [local,{...result,status:'incomplete'}]],
    ['local alias', false, [local,{...local,id:'other',call_id:local.id}]],
    ['wrong target', false, [local,{...local,id:'other',call_id:'second'},{...result,id:'second'}]],
    ['skipped search', true, [search,tool]],
    ['duplicate search', false, [search,{...search,id:'find2'}]],
    ['completed search conflict', false, [{...search,status:'completed'},
      {type:'tool_search_output',id:'found',call_id:'shared',execution:'client',tools:[],status:'completed'},tool]],
    ['image enabled', true, [message], {context_compression:'enabled'}],
    ['image disabled', true, [message], {context_compression:'disabled'}],
    ['image empty', false, [message], {}],
    ['unresolved policy', false, [message], {context_compression:'auto'}],
    ['unexpected policy', false, [message], {context_compression:'disabled',other:1}],
  ];
  const failures = [];
  for (const [name, expected, items, image] of checks) {
    const window = {...value,output:[...items,marker],...(image ? {image} : {})};
    try {
      assert.deepEqual(await readCompactWindow(compactRequest(window)), window);
      if (!expected) failures.push(name);
    } catch (e) {
      if (!(e instanceof ResponseStreamProtocolError)) throw e;
      if (expected) failures.push(name);
    }
  }
  assert.deepEqual(failures, []);
});

test('compact only forwards numbers with an unchanged decimal value', async () => {
  const value = compactResponse();
  value.output.splice(-1, 0, {type:'tool_search_call',id:'find',call_id:'s',
    status:'incomplete',execution:'client',arguments:{n:10,label:'9007199254740993'}});
  const text = JSON.stringify(value);
  for (const numeric of ['1e1','10.000','0.1e2']) {
    const source = text.replace('"n":10', '"n":'+numeric);
    assert.deepEqual(await readCompactWindow(compactRequest(JSON.parse(source),source)), value);
  }
  const accepted = [];
  for (const [key, token] of [['input_tokens','2.00000000000000001'], ['n','9007199254740993'],
      ['n','1e-390'], ['n','1e390'], ['n','-0.10000000000000001']]) {
    const source = text.replace(key === 'n' ? '"n":10' : '"input_tokens":2', '"'+key+'":'+token);
    try {
      await readCompactWindow(compactRequest(JSON.parse(source),source));
      accepted.push(token);
    } catch (e) {
      if (!(e instanceof ResponseStreamProtocolError)) throw e;
    }
  }
  assert.deepEqual(accepted, []);
});

test('compact local results preserve a legacy ID and validate text before forwarding', async () => {
  const value = compactResponse();
  const [message, , , seal] = value.output;
  const cmd = {type:'local_shell_call', id:'cmd', call_id:'op', status:'completed',
    action:{type:'exec', command:['read'], env:{}}};
  const result = {type:'local_shell_call_output', id:'op', output:'ok'};
  const item = {type:'message',id:'a',role:'assistant',status:'completed'};
  const cited = (index, text='🪶') => ({...item, content:[{type:'output_text', text,
    annotations:[{type:'file_citation',file_id:'f',filename:'record',index}]}]});
  const failures = [];
  for (const [name, valid, history] of [
    ['legacy', true, [cmd,result]], ['explicit', true, [cmd,{...result,call_id:'op'}]],
    ['null', false, [cmd,{...result,call_id:null}]], ['orphan', false, [result]],
    ['duplicate', false, [cmd,result,{...result,id:'again',call_id:'op'}]],
    ['late', false, [cmd,{...result,id:'other',call_id:'op'},result]],
    ['conflict', false, [cmd,{...cmd,id:'next',call_id:'other'},{...result,call_id:'other'}]],
    ['code point', true, [cited(1)]], ['outside text', false, [cited(2)]],
    ['broken text', false, [{...message,content:[{type:'input_text',text:'\ud800'}]}]],
    ['broken key', false, [{type:'tool_search_call',id:'s',execution:'client',status:'incomplete',
      arguments:{['\udc00']:1},call_id:'search'}]],
  ]) {
    const window = {...value,output:[...history,seal]}, before = structuredClone(window);
    try {
      assert.deepEqual(await readCompactWindow(compactRequest(window)), before);
      if (!valid) failures.push(name);
    } catch (e) {
      if (!(e instanceof ResponseStreamProtocolError)) throw e;
      if (valid) failures.push(name);
    }
  }
  assert.deepEqual(failures, []);
});

test('compact requires the SDK transport and one intact JSON reply', async () => {
  const value = compactResponse(), text = JSON.stringify(value);
  await assert.rejects(readCompactWindow(Promise.resolve(value)), ResponseStreamProtocolError);
  for (const args of [[text,206], [text,200,{'content-type':'text/plain'}],
    [text,200,{'content-range':'bytes 0-1/2'}], [text,200,{'content-length':'1'}],
    [text.replace('"id":','"id":"other","id":')], [text.slice(0,-1)], [Buffer.from([255])]]) {
    await assert.rejects(readCompactWindow(compactRequest(value,...args)), ResponseStreamProtocolError);
  }
});

const receipt = { header: 'Idempotency-Key', requires_store: true, lookup_field: 'q4t_replay_only',
  lookup_value: true, recovery: 'retrieve_original_resource_or_stream',
  missing_receipt: 'stored_write_outcome_unknown' };
const lookup = { key: 'k', capabilities: { responses: { creation_receipt: receipt } } };

const writePath = '/v1/conversations/conv_x/items';
const receiptPaths = ['/v1/conversations', '/v1/conversations/{conversation_id}',
  '/v1/conversations/{conversation_id}/items', '/v1/chat/completions/{completion_id}'];
function writeOptions(overrides = {}) {
  return { key: 'test-key', capabilities: { application_state: { stored_write_receipts: {
    header: 'Idempotency-Key', match: 'same_client_key_target_and_body', lookup_field: 'q4t_replay_only',
    lookup_value: true, missing_receipt: 'stored_write_outcome_unknown', post_paths: receiptPaths, ...overrides,
  } } } };
}

test('stored write checks capability, target, original body and operation key before POST', async () => {
  let sent = 0;
  const client = { post() { sent++; }, withOptions() { sent++; } };
  const invalid = (path, body, opts) =>
    assert.rejects(recoverStoredWrite(client, path, body, opts), ResponseStreamProtocolError);
  for (const path of ['https://example.invalid/v1/conversations', '/v1/conversations/../items',
    '/v1/conversations/%2e%2e/items', writePath + '\n', writePath + '#item', writePath + '?limit=1',
    writePath + '?include=x', writePath + '?include%ZZ=bad', '/v1/responses', '/v1/chat/completions',
    writePath + '?include=file_search_call.results&include[]=file_search_call.results']) {
    await invalid(path, { items: [] }, writeOptions());
  }
  for (const key of ['', 'bad,duplicate', 'a\n', null, 'a'.repeat(256)]) {
    await invalid(writePath, { items: [] }, { ...writeOptions(), key });
  }
  for (const change of [{ post_paths: receiptPaths[2] }, { post_paths: [receiptPaths[0]] },
    { match: 'same_key' }, { lookup_value: 1 }, { lookup_field: 'retry' },
    { header: 'X-Other' }, { missing_receipt: null }]) {
    await invalid(writePath, { items: [] }, writeOptions(change));
  }
  for (const body of [null, {}, { items: null }, { items: Array(1) }, { items: Array(21).fill({}) },
    { items: [], q4t_replay_only: true }, { items: [], extra_body: {} }]) {
    await invalid(writePath, body, writeOptions());
  }
  for (const metadata of [undefined, 0, [], new Map(), { k: 1 }, { ['k'.repeat(65)]: 'v' }, { k: 'v'.repeat(513) }]) {
    await invalid(receiptPaths[0], { metadata }, writeOptions());
  }
  assert.equal(sent, 0);
});

test('screenshot append binds the saved action and original source', async () => {
  const check = {id:'confirm', code:null};
  const call = {id:'a', type:'computer_call', call_id:'c', action:{type:'screenshot'},
    pending_safety_checks:[check], status:'completed'};
  const shot = {type:'computer_screenshot', image_url:'https://example.invalid/a'};
  const result = {id:'b', type:'computer_call_output', call_id:'c', status:'completed',
    output:shot, acknowledged_safety_checks:[check]};
  const hidden = {...result, output:{type:'computer_screenshot'}};
  const page = {object:'list', data:[call, hidden], first_id:'a', last_id:'b', has_more:false};
  const body = {items:[{id:'a'}, {id:'b'}]}, saved = structuredClone([call, result]);
  const visible = writePath + '?include[]=computer_call_output.output.image_url';
  let sent = 0;
  const read = (path, request, storedToolItems) => recoverStoredWrite({
    buildURL:route => '/v1' + route,
    withOptions() { return {...this}; },
    async post(route, options) {
      sent++;
      assert.equal(this.buildURL(route), path);
      assert.deepEqual(options.body, {...request, q4t_replay_only:true});
      saved[0].action.type = 'wait';
      return page;
    },
  }, path, request, {...writeOptions(), storedToolItems});
  assert.deepEqual(await read(writePath, body, saved), page);
  await assert.rejects(read(writePath, body, saved), ResponseStreamProtocolError);
  await assert.rejects(read(visible, body), ResponseStreamProtocolError);
  for (const output of [{...shot, file_id:'f'}, {...shot, image_url:'AB=='}, hidden.output])
    await assert.rejects(read(writePath, {items:[call, {...result, output}]}), ResponseStreamProtocolError);
  await assert.rejects(read(visible, body, [hidden]), ResponseStreamProtocolError);
  assert.equal(sent, 6);
  assert.ok(shot.image_url);
});

test('keyed append retains old annotations and scores only for matching receipts', async () => {
  const part = {type:'output_text', text:'x', annotations:[{type:'file_path',file_id:'f',index:0.5}],
    logprobs:[{token:'x',bytes:[256],logprob:0.01,top_logprobs:[]}]};
  const row = {id:'msg_a',type:'message',role:'assistant',status:'completed',content:[part]};
  const page = {object:'list',data:[row],first_id:'msg_a',last_id:'msg_a',has_more:false};
  const body = {items:[structuredClone(row)]};
  const target = writePath + '?include=message.output_text.logprobs';
  const read = () => recoverStoredWrite({
    buildURL:route => '/v1' + route,
    withOptions() { return {...this}; },
    post(route, options) {
      assert.equal(this.buildURL(route), target);
      assert.equal(options.body.q4t_replay_only, true);
      return compactRequest(page);
    },
  }, target, body, writeOptions());
  assert.deepEqual(await read(), page);
  for (const field of ['logprob','bytes']) {
    const old = part.logprobs[0][field];
    part.logprobs[0][field] = field === 'logprob' ? 0.02 : [120];
    await assert.rejects(read(), ResponseStreamProtocolError);
    part.logprobs[0][field] = old;
  }
  part.annotations[0].index = 0;
  await assert.rejects(read(), ResponseStreamProtocolError);
});

test('keyed append rejects rounded rewrites, including top probabilities', async () => {
  const part = {type:'output_text', text:'x', annotations:[{type:'file_path',file_id:'f',index:1}],
    logprobs:[{token:'x',bytes:[120],logprob:0,top_logprobs:[{token:'y',bytes:[121],logprob:-0.3}]}]};
  const row = {id:'msg_a',type:'message',role:'assistant',status:'completed',content:[part]};
  const page = {object:'list',data:[row],first_id:'msg_a',last_id:'msg_a',has_more:false};
  const body = {items:[structuredClone(row)]};
  const target = writePath + '?include=message.output_text.logprobs';
  function read(key, token) {
    const raw = JSON.stringify(page).replace(key, token);
    assert.notEqual(raw, JSON.stringify(page));
    assert.equal(JSON.stringify(JSON.parse(raw)), JSON.stringify(page));
    return recoverStoredWrite({
      buildURL:route => '/v1' + route,
      withOptions() { return {...this}; },
      post:() => compactRequest(JSON.parse(raw), raw),
    }, target, body, writeOptions());
  }
  assert.deepEqual(await read('"index":1', '"index":1e0'), page);
  assert.deepEqual(await read('-0.3', '-0.29999999999999999'), page);
  for (const [key, token] of [['"index":1','"index":1.00000000000000001'],
    ['"logprob":0','"logprob":1e-400'],['"logprob":0','"logprob":-1e-400'],
    ['[120]','[120.000000000000001]'],['[121]','[121.000000000000001]'],
    ['-0.3','-0.30000000000000001']]) {
    await assert.rejects(read(key, token), ResponseStreamProtocolError, token);
  }
});

test('append coordinates compare numeric zero but reject lost precision', async () => {
  const original = {id:'origin', type:'computer_call', status:'completed', call_id:'c',
    pending_safety_checks:[], actions:[{type:'drag', path:[{x:1, y:-0}]}]};
  const page = {object:'list', first_id:original.id, last_id:original.id, data:[original], has_more:false};
  function lookup(token) {
    const raw = JSON.stringify(page).replace('"x":1', '"x":' + token);
    const post = () => compactRequest(JSON.parse(raw), raw);
    return recoverStoredWrite({post}, writePath, {items:[{id:original.id}]},
      {...writeOptions(), storedToolItems:[original]});
  }
  for (const token of ['1.0','1e0']) assert.equal((await lookup(token)).data[0].id, original.id);
  for (const token of ['1.00000000000000001','true'])
    await assert.rejects(lookup(token), ResponseStreamProtocolError);
});

test('locally saved messages survive an async update and bind the original order', async () => {
  const item = {id:'a', type:'message', role:'user', status:'completed', content:[{type:'input_text', text:'same'}]};
  const other = {...item, id:'b'};
  let saved = structuredClone([item, other]);
  const body = {items:[{id:'a', type:null}, {id:'b'}]};
  const page = {object:'list', first_id:'a', last_id:'b', data:[item,other], has_more:false};
  let sent = 0;
  const lookup = reply => recoverStoredWrite({async post(path, options) {
    sent++;
    assert.deepEqual(options.body, {...body, q4t_replay_only:true});
    saved[0].content[0].text = 'late';
    return reply;
  }}, writePath, body, {...writeOptions(), storedMessageItems:saved});
  assert.deepEqual(await lookup(page), page);
  assert.equal(item.content[0].text, 'same');
  await assert.rejects(lookup(page), ResponseStreamProtocolError);
  saved = structuredClone([item,other]);
  await assert.rejects(lookup({...page, first_id:'b', last_id:'a', data:[other,item]}), ResponseStreamProtocolError);
  assert.equal(sent, 3);
  const failed = new Error('first lookup failed');
  await assert.rejects(recoverStoredWrite({async post() {sent++; throw failed;}}, writePath, body,
    {...writeOptions(), storedMessageItems:saved}), error => error === failed);
  assert.equal(sent, 4);
});

test('local message originals must correspond to unique references before POST', async () => {
  const item = {id:'a', type:'message', role:'assistant', status:'completed', content:[{type:'refusal', refusal:'stop'}]};
  const missing = {...item, content:[{type:'output_text', text:'x', annotations:[]}]};
  const tool = {id:'a', type:'function_call_output', call_id:'f', status:'completed', output:'v1'};
  const cycle = structuredClone(item);
  cycle.content.push(cycle);
  const sparse = new Array(1);
  const ref = {id:'a'};
  const pair = [ref, {id:'b'}];
  let sent = 0;
  for (const [items, storedMessageItems, storedToolItems, path=writePath] of [
    [[ref],[item],null,'/v1/conversations'], [[ref],[cycle]], [[ref],[missing]],
    [[ref],[{...item,role:'user'}]], [[ref,ref],[item]], [pair,[item,item]], [pair,[item],[tool]],
    [[item],[item]], [Array(21).fill(ref),[item]], [[ref],sparse], [[ref],Object.assign([item],{extra:1})],
    [[ref],[{...item,content:Object.assign([...item.content],{extra:1})}]],
  ]) {
    await assert.rejects(recoverStoredWrite({post() { sent++; }}, path, {items},
      {...writeOptions(), storedMessageItems, storedToolItems}), ResponseStreamProtocolError);
  }
  assert.equal(sent, 0);
});

test('stored append keeps retained result checks local and immutable across await', async () => {
  const row = { id: '__proto__', type: 'function_call_output', call_id: 'original', status: 'completed',
    output: [{ type: 'input_text', text: 'answer' }] };
  const page = { object: 'list', data: [row], first_id: row.id, last_id: row.id, has_more: false };
  const request = { items: [{ type: null, id: row.id }] };
  const saved = structuredClone([row]);
  let sent = 0;
  const call = (result, change = false) => recoverStoredWrite({ async post(path, options) {
    sent++;
    assert.equal(path, writePath.slice(3));
    assert.deepEqual(options.body, { ...request, q4t_replay_only: true });
    if (change) saved[0].output[0].text = 'later';
    return result;
  } }, writePath, request, { ...writeOptions(), storedToolItems: saved });
  assert.deepEqual(await call(page), page);
  assert.deepEqual(saved, [row]);
  for (const patch of [{ call_id: 'other' }, { output: 'changed' }, { status: 'incomplete' }]) {
    await assert.rejects(call({ ...page, data: [{ ...row, ...patch }] }), ResponseStreamProtocolError);
  }
  assert.deepEqual(await call(page, true), page);
  assert.deepEqual(request, { items: [{ type: null, id: row.id }] });
  assert.equal(sent, 5);
});

test('invalid, repeated or conflicting original outputs fail before lookup', async () => {
  const row = { id: 'out', type: 'function_call_output', call_id: 'a', status: 'completed', output: '42' };
  const ref = { id: row.id };
  let sent = 0;
  const client = { async post() { sent++; } };
  const reject = (items, storedToolItems, path = writePath) => assert.rejects(
    recoverStoredWrite(client, path, { items }, { ...writeOptions(), storedToolItems }), ResponseStreamProtocolError);
  for (const saved of [[], [null], {}, [{ ...row, call_id: '' }], [{ ...row, call_id: 1 }],
      [{ ...row, output: Array(1) }], [{ ...row, output: '\ud800' }],
      [{ ...row, output: [{ type: 'input_text', text: '\udfff' }] }],
      [{ ...row, output: 42 }], [{ ...row, id: 'unknown' }], [{ ...row, type: 'function_call' }]]) {
    await reject([ref], saved);
  }
  await reject([ref, { id: 'other' }], [row, row]);
  await reject([ref, ref], [row]);
  await reject([{ ...ref, extra: true }], [row]);
  await reject([{ ...row, output: 'other' }], [row]);
  await reject([{ ...row, call_id: 'wrong' }], [row]);
  await reject([ref], [row], '/v1/conversations');
  assert.equal(sent, 0);
});

test('stored append binds shell and patch entries to retained public items', async () => {
  const rows = [
    { type: 'shell_call', id: 's', call_id: 'c', environment: null, status: 'completed',
      action: { commands: ['one'], timeout_ms: null, max_output_length: null } },
    { type: 'shell_call_output', id: 'o', call_id: 'c', status: 'completed', max_output_length: null,
      output: [{ stdout: 'a', stderr: '', outcome: { type: 'exit', exit_code: 0 } }] },
    { type: 'apply_patch_call', id: 'p', call_id: 'edit', status: 'completed',
      operation: { type: 'create_file', path: 'a', diff: 'text' } },
    { type: 'apply_patch_call_output', id: 'q', call_id: 'edit', status: 'failed', output: null },
    { type: 'local_shell_call', id: 'l', call_id: 'local', status: 'completed',
      action: { type: 'exec', command: ['two'], env: { ['__proto__']: 'value' } } },
    { type: 'local_shell_call_output', id: 't', call_id: 'local', output: 'ok' },
  ];
  const body = { items: [{ id: 's', type: 'shell_call', call_id: 'c', action: { commands: ['one'] } },
    { id: 'o', type: 'item_reference' }, { id: 'p' }, { id: 'q' }, { id: 'l' },
    { id: 't', type: 'local_shell_call_output', output: 'ok' }] };
  const page = { object: 'list', data: rows, has_more: false, first_id: 's', last_id: 't' };
  let sent = 0;
  const lookup = data => recoverStoredWrite({ async post(path, options) {
    sent++;
    assert.deepEqual(options.body, { ...body, q4t_replay_only: true });
    return { ...page, data };
  } }, writePath, body, { ...writeOptions(), storedToolItems: [...rows].reverse() });
  assert.deepEqual(await lookup(rows), page);
  for (const [i, change] of [[0, { action: { ...rows[0].action, timeout_ms: 0 } }],
    [1, { output: [{ ...rows[1].output[0], stderr: 'changed' }] }],
    [2, { operation: { ...rows[2].operation, path: 'b' } }],
    [3, { output: '' }], [4, { action: { ...rows[4].action, env: {} } }], [5, { call_id: 't' }]]) {
    const data = structuredClone(rows);
    Object.assign(data[i], change);
    await assert.rejects(lookup(data), ResponseStreamProtocolError);
  }
  assert.equal(sent, 7);
});

test('discovery receipts check decimal tokens and accept signed zero', async () => {
  const row = { type: 'tool_search_call', id: 'c', execution: 'server', call_id: null,
    status: 'in_progress', arguments: { pending: [0, true, null] } };
  const page = { object:'list', first_id:'c', last_id:'c', has_more:false, data:[row] };
  const read = (number, reference) => {
    const raw = JSON.stringify(page).replace('[0,', '[' + number + ',');
    const client = { post: () => compactRequest(JSON.parse(raw), raw) };
    const options = reference ? { ...writeOptions(), storedToolItems:[row] } : writeOptions();
    return recoverStoredWrite(client, writePath, { items:[reference ? { id:'c' } : row] }, options);
  };
  for (const reference of [false, true]) {
    const result = await read('-0.0', reference);
    assert.ok(Object.is(result.data[0].arguments.pending[0], -0));
    for (const bad of ['1e-400', 'false', 'null', '"0"', '0.125']) {
      await assert.rejects(read(bad, reference), ResponseStreamProtocolError);
    }
  }
});

test('discovery records keep public defaults without dispatch', async () => {
  const child = { type: 'function', name: 'read', parameters: { properties: { authorization: { const: true } } } };
  const ns = { type: 'namespace', name: 'project', description: 'docs', tools: [child] };
  const add = { type: 'additional_tools', id: 'a', role: 'developer', tools: [{ ...child, strict: null }] };
  const call = { type: 'tool_search_call', id: 'c', execution: 'server', call_id: null,
    status: 'in_progress', arguments: { pending: [1, true, null] } };
  const result = { type: 'tool_search_output', id: 'o', execution: 'client', call_id: 'query',
    status: 'completed', tools: [ns] };
  const rows = [add, call, result];
  const body = { items: [{ ...add, tools: [child] }, { type: 'item_reference', id: 'c' }, { id: 'o' }] };
  let sent = 0;
  const lookup = (storedToolItems, data) => recoverStoredWrite({ async post(path, options) {
    sent++;
    assert.deepEqual(options.body, { ...body, q4t_replay_only: true });
    return { object: 'list', data, first_id: 'a', last_id: 'o', has_more: false };
  } }, writePath, body, { ...writeOptions(), storedToolItems });
  assert.deepEqual((await lookup([...rows].reverse(), rows)).data, rows);
  for (const [i, change] of [[1, { arguments: { pending: [1, 1, null] } }], [2, { call_id: 'other' }],
    [2, { tools: [{ ...ns, tools: [{ ...child, strict: null }] }] }]]) {
    const data = structuredClone(rows);
    Object.assign(data[i], change);
    assert.deepEqual((await lookup([add], data)).data, data);
    await assert.rejects(lookup([rows[i]], data), ResponseStreamProtocolError);
  }
  assert.equal(sent, 7);
});

test('discovery rejects private or non-JSON local history', async () => {
  let sent = 0;
  const call = { type: 'tool_search_call', id: 'a', status: 'completed', call_id: 'x', execution: 'client' };
  const mcp = { type: 'mcp', server_label: 'project', headers: { example: 'fixture' } };
  const loop = [];
  loop.push(loop);
  const invalid = [loop, [NaN], Infinity, { x: 3n }, { y: undefined }, { ['\ud800']: 3 }, new Array(2)];
  for (const extra of [undefined, 1n, NaN, true]) invalid.push(Object.assign([1], { extra }));
  invalid.push(Object.assign(new Array(1), { extra: 1 }));
  for (const row of [{ type: 'additional_tools', id: 'a', role: 'developer', tools: [mcp] }, call,
    ...invalid.map(args => ({ ...call, arguments: args }))]) {
    await assert.rejects(recoverStoredWrite({ async post() { sent++; } }, writePath, { items: [{ id: 'a' }] },
      { ...writeOptions(), storedToolItems: [row] }), ResponseStreamProtocolError);
  }
  assert.equal(sent, 0);
});

test('local action rejects non-JSON originals before lookup', async () => {
  let sent = 0;
  const row = { type: 'local_shell_call', id: 'a', call_id: 'c', status: 'completed' };
  for (const fields of [{ env: new Map() }, { env: { ['\ud800']: 'value' } }, { timeout_ms: NaN }]) {
    const local = { ...row, action: { type: 'exec', command: ['a'], env: {}, ...fields } };
    await assert.rejects(recoverStoredWrite({ async post() { sent++; } }, writePath, { items: [{ id: 'a' }] },
      { ...writeOptions(), storedToolItems: [local] }), ResponseStreamProtocolError);
  }
  assert.equal(sent, 0);
});

test('stored append binds approvals and custom results only for retained IDs', async () => {
  const ask = { type: 'mcp_approval_request', id: 'a', server_label: 'project', name: 'read', arguments: '{}' };
  const decision = { type: 'mcp_approval_response', id: 'b', approval_request_id: 'a', request_id: 'a',
    approve: false, reason: null };
  const tool = { type: 'custom_tool_call', id: 'c', call_id: 'a'.repeat(257), input: 'version', name: 'read' };
  const result = { type: 'custom_tool_call_output', id: 'd', call_id: tool.call_id, output: '794' };
  const rows = [ask, decision, tool, result];
  const body = { items: rows.map(({ id }) => ({ id })) };
  const page = { object: 'list', data: rows, has_more: false, first_id: 'a', last_id: 'd' };
  let sent = 0;
  const lookup = (storedToolItems, data) => recoverStoredWrite({ async post() {
    sent++;
    return { ...page, data };
  } }, writePath, body, { ...writeOptions(), storedToolItems });
  for (const bad of [{ ...decision, approve: 1 }, { ...decision, request_id: 'other' },
    { ...ask, arguments: '\ud800' }, { ...result, status: 'completed' }]) {
    await assert.rejects(lookup([bad], rows), ResponseStreamProtocolError);
  }
  const wrong = { ...result, type: 'function_call_output', status: 'completed' };
  await assert.rejects(lookup([wrong, tool], rows), ResponseStreamProtocolError);
  assert.equal(sent, 0);
  assert.deepEqual(await lookup([...rows].reverse(), rows), page);
  for (const [index, change] of [[0, { name: 'other' }], [1, { approve: true }],
    [1, { approval_request_id: 'other', request_id: 'other' }], [2, { input: 'tests' }], [3, { output: 'other' }]]) {
    const altered = structuredClone(rows);
    Object.assign(altered[index], change);
    await assert.rejects(lookup(rows, altered), ResponseStreamProtocolError);
    assert.deepEqual((await lookup([rows[(index + 1) % 4]], altered)).data, altered);
  }
  assert.equal(sent, 11);
});

test('stored append matches order, function output, references and text without dispatching', async () => {
  const request = { items: [{ id: 'item_old' }, { type: 'function_call_output', call_id: 'c', output: '42' },
    { role: 'user', content: 'ok' }] };
  const reply = { object: 'list', first_id: 'item_old', last_id: 'item_b', has_more: false,
    data: [{ id: 'item_old', type: 'message', role: 'user', status: 'completed',
      content: [{ type: 'input_text', text: 'earlier' }] }, { id: 'item_a', status: 'completed', ...request.items[1] },
      { id: 'item_b', type: 'message', role: 'user', status: 'completed',
        content: [{ type: 'input_text', text: 'ok' }] }] };
  const signal = new AbortController().signal;
  const client = { async post(path, options) {
    assert.equal(path, writePath.slice(3));
    assert.deepEqual(options, { maxRetries: 0, fetchOptions: { redirect: 'error' }, headers: { 'Idempotency-Key': 'test-key' },
      signal, body: { ...request, q4t_replay_only: true } });
    return reply;
  } };
  assert.deepEqual(await recoverStoredWrite(client, writePath, request, { ...writeOptions(), signal }), reply);
  for (const [i, change] of [[0, { id: 'other' }], [1, { id: 'item_b' }], [1, { output: '43' }],
    [1, { call_id: 'other' }], [2, { role: 'assistant' }], [2, { content: [] }]]) {
    const bad = structuredClone(reply);
    Object.assign(bad.data[i], change);
    bad.first_id = bad.data[0].id;
    await assert.rejects(recoverStoredWrite({ post: async () => bad }, writePath, request,
      writeOptions()), ResponseStreamProtocolError);
  }
  assert.equal(Object.hasOwn(request, 'q4t_replay_only'), false);
});

test('web history binds restored images and requested sources', async () => {
  const web = { id: 'ws', type: 'web_search_call', status: 'completed' };
  const image = { type: 'image_result', image_url: 'https://example.org/a',
    source_website_url: 'https://example.org', image_height: 50 };
  const row = { ...web, results: [image] };
  const action = { type: 'search', sources: [{ type: 'url', url: 'https://example.org' }] };
  const target = writePath + '?include%5B%5D=web_search_call.results';
  const both = target + '&include%5B%5D=web_search_call.action.sources';
  async function read(path, source, item) {
    const page = { object: 'list', data: [item], has_more: false, first_id: 'ws', last_id: 'ws' };
    const post = async () => page;
    const client = { post, withOptions: () => ({ post, buildURL: path => path }) };
    assert.deepEqual(await recoverStoredWrite(client, path, {items:[source]}, writeOptions()), page);
  }
  const ref = { type: 'item_reference', id: 'ws' };
  for (const source of [ref, web]) {
    await read(target, source, row);
    await read(writePath, source, { ...web, results: null });
    for (const bad of [{ ...row, results: [{}] }, { ...row, results: [{...image, image_width:true}] },
      { ...row, action: null }, { ...row, status: 'other' }]) {
      await assert.rejects(read(target, source, bad), ResponseStreamProtocolError);
    }
    await assert.rejects(read(writePath, source, row), ResponseStreamProtocolError);
  }
  await read(both, ref, {...row, action});
  await assert.rejects(read(target, ref, {...row, action}), ResponseStreamProtocolError);
  await assert.rejects(read(target, row, {...row, results: [{...image, image_height:60}]}),
    ResponseStreamProtocolError);
  async function raw(token) {
    const reply = { object: 'list', data: [row], has_more: false, first_id: 'ws', last_id: 'ws' };
    const text = JSON.stringify(reply).replace('"image_height":50', '"image_height":' + token);
    const post = () => compactRequest(JSON.parse(text), text);
    const client = { post, withOptions: () => ({ post, buildURL: path => path }) };
    return recoverStoredWrite(client, target, {items:[ref]}, writeOptions());
  }
  assert.deepEqual((await raw('50e0')).data, [row]);
  for (const token of ['50.000000000000001', '9007199254740993']) {
    await assert.rejects(raw(token), ResponseStreamProtocolError);
  }
  await assert.rejects(read(target, ref, {...row, results:[{...image, caption:'\ud800'}]}),
    ResponseStreamProtocolError);
});
test('stored references require complete items and requested media on a single POST', async () => {
  const request = { items: [{ type: 'item_reference', id: 'a' }] };
  const hidden = { type: 'input_image', image_url: null, detail: 'auto' };
  const row = { id: 'a', type: 'message', role: 'user', status: 'completed', content: [hidden] };
  const page = { object: 'list', data: [row], has_more: false, first_id: 'a', last_id: 'a' };
  let sent = 0, reply = page;
  const post = async () => { sent++; return reply; };
  const client = { post, withOptions: () => ({ post, buildURL: path => path }) };
  const target = writePath + '?include%5B%5D=message.input_image.image_url';
  assert.deepEqual(await recoverStoredWrite(client, writePath, request, writeOptions()), page);
  for (const item of [row, { id: 'a', type: 'message' }, { id: 'a', type: 'item_reference' },
    { ...row, content: [{ type: 'input_text' }] },
    { ...row, content: [{ ...hidden, image_url: 'data:image/png;base64,AB==' }] },
    { ...row, content: [{ type: 'input_file', file_id: 'f', file_data: 'AA==' }] },
    { id: 'a', type: 'custom_tool_call_output', call_id: 'call', output: [hidden] },
    { id: 'a', type: 'function_call', name: 'read', call_id: 'c', status: 'completed' }]) {
    reply = { ...page, data: [item] };
    sent = 0;
    await assert.rejects(recoverStoredWrite(client, target, request, writeOptions()), ResponseStreamProtocolError);
    assert.equal(sent, 1);
  }
  assert.deepEqual(request, { items: [{ type: 'item_reference', id: 'a' }] });
});

test('stored builtins check closed declarations without interpreting user schemas', async () => {
  const check = tool => {
    const row = { id: 'a', type: 'additional_tools', role: 'developer', tools: [tool] };
    const page = { object: 'list', has_more: false, first_id: 'a', last_id: 'a', data: [row] };
    return recoverStoredWrite({ post: async () => page }, writePath, { items: [{ id: 'a' }] }, writeOptions());
  };
  const fn = { type: 'function', name: 'find', strict: false,
    parameters: { properties: { constructor: { type: 'integer' } } } };
  await check(fn);
  await assert.rejects(check({ ...fn, constructor: 1 }), ResponseStreamProtocolError);
  const web = { type: 'web_search', search_content_types: ['image'], image_settings: { max_results: 128 } };
  await check(web);
  for (const change of [{ search_content_types: ['text'] }, { search_content_types: ['image','image'] },
    { image_settings: { max_results: 129 } }, { image_settings: { max_results: true } },
    { filters: { allowed_domains: ['bad/domain'] } }]) {
    await assert.rejects(check({ ...web, ...change }), ResponseStreamProtocolError);
  }
});

test('stored output text checks numeric bounds adjacent to schema references', async () => {
  const mark = { type: 'file_citation', index: 0, filename: 'notes.md', file_id: 'f' };
  const token = { token: 'A', logprob: -0.5, bytes: [0, 255], top_logprobs: [] };
  const read = (annotation, score) => {
    const part = { type: 'output_text', text: 'A', annotations: [annotation], logprobs: [score] };
    const row = { id: 'm', type: 'message', role: 'assistant', status: 'completed', content: [part] };
    const page = { object: 'list', has_more: false, first_id: 'm', last_id: 'm', data: [row] };
    const post = async () => page;
    const client = { post, withOptions: () => ({ post, buildURL: path => path }) };
    return recoverStoredWrite(client, writePath + '?include=message.output_text.logprobs',
      { items: [{ id: 'm' }] }, writeOptions());
  };
  await read(mark, token);
  for (const change of [{ index: -1 }, { index: true }, { index: 0.5 }, { file_id: '' }]) {
    await assert.rejects(read({ ...mark, ...change }, token), ResponseStreamProtocolError);
  }
  for (const change of [{ logprob: 1 }, { logprob: '0' }, { bytes: [256] }, { bytes: [true] }]) {
    await assert.rejects(read(mark, { ...token, ...change }), ResponseStreamProtocolError);
  }
});

test('only inferred outputs require a consistent call prefix', async () => {
  const call = { type: 'function_call', call_id: 'first', name: 'lookup', arguments: '{}' };
  const other = { type: 'custom_tool_call', call_id: 'first', name: 'scan', input: 'query' };
  const second = { ...call, call_id: 'second', name: 'version' };
  const output = { type: 'function_call_output', name: 'version', output: [{ type: 'input_text', text: 'v1' }] };
  const caller = { type: 'program', caller_id: 'p' };
  const owned = { ...call, caller };
  const answer = { type: 'function_call_output', call_id: 'first', output: 'ok', caller };
  const wildcard = { type: 'function_call_output', output: 'v1' };
  const another = { ...wildcard, name: 'lookup' };
  const lookup = async (...items) => {
    const data = items.map((item, i) => {
      const row = { ...item, id: 'i' + i };
      if (['function_call', 'function_call_output'].includes(item.type)) row.status = 'completed';
      if (item === output || item === wildcard) row.call_id = 'second';
      if (item === another) row.call_id = 'first';
      return row;
    });
    const page = { object: 'list', data, has_more: false, first_id: 'i0', last_id: data.at(-1).id };
    assert.deepEqual(await recoverStoredWrite({ post: async () => page }, writePath, { items }, writeOptions()), page);
  };
  await lookup(owned, answer, second, output);
  await lookup(second, output, call, other);
  await lookup(call, other, second, { ...output, call_id: 'second' });
  for (const prefix of [[call, other], [owned, answer, other],
    [owned, { ...answer, caller: { ...caller, caller_id: 'q' } }]]) {
    await assert.rejects(lookup(...prefix, second, output), ResponseStreamProtocolError);
  }
  const explicit = { ...output, call_id: 'second' };
  const custom = { type: 'custom_tool_call_output', call_id: 'second', output: 'archived' };
  await lookup(explicit, second);
  await lookup(explicit, custom);
  await lookup(output, { ...second, caller });
  await lookup(wildcard, call, another);
  await lookup(output, another);
  for (const rows of [[output, second], [output, explicit], [custom, output], [output, custom],
    [wildcard, another], [second, wildcard, another], [output, { ...second, caller }, call, another]]) {
    await assert.rejects(lookup(...rows), ResponseStreamProtocolError);
  }
});

test('referenced tools bind only direct calls in the page, in either order', async () => {
  const read = async (...data) => {
    const request = { items: data.map(({ id }) => ({ id })) };
    const page = { object: 'list', data, has_more: false, first_id: data[0].id, last_id: data.at(-1).id };
    const result = await recoverStoredWrite({ post: async () => page }, writePath, request, writeOptions());
    assert.deepEqual(result, page);
  };
  const call = { id: 'a', type: 'function_call', call_id: '__proto__', name: 'read',
    arguments: '{"partial":', namespace: 'docs', status: 'incomplete' };
  const out = { id: 'b', type: 'function_call_output', call_id: call.call_id, name: 'read',
    namespace: 'docs', output: 'ok', caller: null, status: 'in_progress' };
  const custom = { id: 'c', type: 'custom_tool_call', call_id: 'two', input: 'q', name: 'get' };
  const result = { id: 'd', type: 'custom_tool_call_output', call_id: 'two',
    output: [{ type: 'input_text', text: 'ok' }] };
  const program = { type: 'program', caller_id: 'owner' };
  await read(out, call, result, custom);
  await read(out, { ...out, id: 'old' });
  await read(call, { ...call, id: 'other' });
  await read({ ...call, caller: program }, { ...out, name: 'other' });
  for (const change of [{ call_id: [] }, { name: null }, { arguments: {} }, { status: 'bad' },
    { async: 1 }, { async_: false }, { caller: { type: 'direct', caller_id: 'p' } },
    { caller: { type: 'program' } }, { namespace: null }, { created_by: 2 }]) {
    await assert.rejects(read({ ...call, ...change }), ResponseStreamProtocolError);
  }
  for (const rows of [[call, { ...out, name: 'other' }], [{ ...out, namespace: 'other' }, call],
    [call, { ...out, caller: program }], [custom, { ...out, call_id: 'two' }],
    [{ ...result, call_id: call.call_id }, call], [out, { ...out, id: 'old' }, call],
    [call, out, { ...call, id: 'other' }], [{ ...custom, input: [] }],
    [{ ...out, call_id: null }], [{ ...result, output: [{ ...result.output[0], extra: 0 }] }]]) {
    await assert.rejects(read(...rows), ResponseStreamProtocolError);
  }
});

test('referenced MCP approvals preserve false and check the request alias', async () => {
  const request = { items: [{ id: 'ask', type: null }, { id: 'reply', type: 'item_reference' }] };
  const ask = { id: 'ask', type: 'mcp_approval_request', arguments: '{}', name: 'read', server_label: 'docs' };
  const reply = { id: 'reply', type: 'mcp_approval_response', approval_request_id: 'ask',
    request_id: 'ask', approve: false, reason: null };
  const page = { object: 'list', data: [ask, reply], has_more: false, first_id: 'ask', last_id: 'reply' };
  const read = body => recoverStoredWrite({ post: async () => body }, writePath, request, writeOptions());
  assert.deepEqual(await read(page), page);
  for (const [index, change] of [[0, { arguments: {} }], [0, { server_label: null }],
    [1, { approve: 0 }], [1, { request_id: 'other' }], [1, { reason: [] }]]) {
    const bad = structuredClone(page);
    Object.assign(bad.data[index], change);
    await assert.rejects(read(bad), ResponseStreamProtocolError);
  }
});

test('stored append matches the owner and implicit call with earlier history', async () => {
  const caller = { type: 'program', caller_id: 'p' };
  const call = { type: 'function_call', call_id: 'one', name: 'read', arguments: '{}', caller, async: true };
  const out = { type: 'function_call_output', output: '42', caller };
  const request = { items: [call, out, { type: out.type, output: 'old' }] };
  const data = [{ ...call, id: 'a', status: 'completed' },
    { ...out, id: 'b', call_id: 'one', status: 'completed' },
    { ...request.items[2], id: 'c', call_id: 'prior', status: 'completed' }];
  const reply = { object: 'list', data, has_more: false, first_id: 'a', last_id: 'c' };
  const read = page => recoverStoredWrite({ post: async () => page }, writePath, request, writeOptions());
  assert.deepEqual(await read(reply), reply);
  for (const [i, change] of [[0, { async: 1 }], [0, { caller: { type: 'direct' } }],
    [1, { caller: { type: 'program', caller_id: 'other' } }], [1, { call_id: 'wrong' }],
    [1, { status: null }], [2, { call_id: 'one' }], [2, { call_id: '' }]]) {
    const bad = structuredClone(reply);
    Object.assign(bad.data[i], change);
    await assert.rejects(read(bad), ResponseStreamProtocolError);
  }
});

test('stored append matches visible images and file identity without modifying the request', async () => {
  const image = { type: 'input_image', detail: 'auto', image_url: 'data:image/png;base64,AQ==' };
  const file = { type: 'input_file', file_id: 'file_a' };
  const request = { items: [{ role: 'user', content: [image, file] }] };
  const original = structuredClone(request);
  for (const query of ['', '?include%5B%5D=message.input_image.image_url']) {
    const row = { id: 'a', type: 'message', role: 'user', status: 'completed',
      content: [{ ...image, image_url: query ? image.image_url : null }, file] };
    const reply = { object: 'list', data: [row], has_more: false, first_id: 'a', last_id: 'a' };
    const read = page => {
      const post = async () => page;
      const client = { post, withOptions: () => ({ post, buildURL: path => path }) };
      return recoverStoredWrite(client, writePath + query, request, writeOptions());
    };
    assert.deepEqual(await read(reply), reply);
    for (const [i, change] of [[0, { image_url: 'other' }], [1, { file_id: 'file_b' }]]) {
      const bad = structuredClone(reply);
      Object.assign(bad.data[0].content[i], change);
      await assert.rejects(read(bad), ResponseStreamProtocolError);
    }
    assert.deepEqual(request, original);
  }
});

test('matching public messages still require a valid submitted media source', async () => {
  const image = {type:'input_image', detail:'auto', image_url:'data:image/png;base64,AQ=='};
  const file = {type:'input_file', file_data:''};
  for (const query of ['', '?include%5B%5D=message.input_image.image_url']) {
    for (const [part, valid] of [
      [image, true], [file, true], [{...image, file_id:null}, true],
      [{...image, image_url:null, file_id:'file_ok'}, true],
      [{...image, image_url:null}, false], [{...image, file_id:'file_ok'}, false],
      [{...image, image_url:'data:image/png;base64,AB=='}, false],
      [{...file, file_id:'file_ok'}, false], [{...file, filename:null}, false],
      [{type:'input_file'}, false], [{...file, prompt_cache_breakpoint:null}, false],
    ]) {
      const request = {items:[{role:'user', content:[part]}]};
      const original = structuredClone(request);
      const shown = !query && 'image_url' in part ? {...part, image_url:null} : part;
      const row = {id:'a', type:'message', role:'user', status:'completed', content:[shown]};
      const page = {object:'list', data:[row], has_more:false, first_id:'a', last_id:'a'};
      let sent = 0;
      const post = async () => { sent++; return page; };
      const client = {post, withOptions:() => ({post, buildURL:path => path})};
      const pending = recoverStoredWrite(client, writePath + query, request, writeOptions());
      if (valid) assert.deepEqual(await pending, page);
      else await assert.rejects(pending, ResponseStreamProtocolError);
      assert.equal(sent, 1);
      assert.deepEqual(request, original);
    }
  }
});

test('append checks the submitted message form while retaining old phase receipts', async () => {
  const text = {type:'input_text', text:'old'};
  const answer = {type:'output_text', text:'answer', annotations:[]};
  const old = {role:'user', content:'old', phase:'commentary'};
  const retained = {type:'message', id:'a', role:'assistant', status:'completed',
    phase:'final_answer', content:[text]};
  for (const [source, valid] of [
    [old,true], [{...old, phase:null},true], [retained,true], [{...retained, content:[answer]},true],
    [{...old, phase:false},false], [{...old, phase:'unknown'},false],
    [{...old, role:'invented'},false], [{...old, status:'completed'},false],
    [{...retained, content:[text,answer]},false], [{...retained, content:[{...text, text:1}]},false],
    [{...retained, role:'developer'},false], [{...retained, status:'unknown'},false],
  ]) {
    const body = {items:[source]};
    const original = structuredClone(body);
    const parts = typeof source.content === 'string' ? [text] : source.content;
    const content = parts.map(p => p.type === 'output_text' ? {...p, logprobs:[]} : p);
    const row = {...source, type:'message', id:'a', status:source.status ?? 'completed', content};
    const page = {object:'list', data:[row], has_more:false, first_id:'a', last_id:'a'};
    let sent = 0;
    const post = async () => { sent++; return page; };
    const client = {post, withOptions:() => ({post, buildURL:path => path})};
    const lookup = recoverStoredWrite(client, writePath, body, writeOptions());
    if (valid) assert.deepEqual(await lookup, page);
    else await assert.rejects(lookup, ResponseStreamProtocolError);
    assert.equal(sent, 1);
    assert.deepEqual(original, body);
  }
});

test('exact legacy metadata requires the original message and a matching projection', async () => {
  const token = {token:'A', bytes:[65], logprob:1, top_logprobs:[]};
  const message = score => ({id:'m', type:'message', role:'assistant', status:'completed',
    content:[{type:'output_text', text:'A', annotations:[], logprobs:[score]}]});
  const lookup = (source, reply) => {
    const page = {object:'list', first_id:'m', last_id:'m', has_more:false, data:[reply]};
    const post = async () => page;
    const client = {post, withOptions:() => ({post, buildURL:path => path})};
    return recoverStoredWrite(client, writePath+'?include=message.output_text.logprobs',
      {items:[source]}, writeOptions());
  };
  const old = message(token);
  const valid = message({...token, logprob:-1});
  await lookup(old, old);
  await assert.rejects(lookup(old, valid), ResponseStreamProtocolError);
  const bad = message({...token, bytes:[true]});
  await assert.rejects(lookup(bad, bad), ResponseStreamProtocolError);
  for (const ref of [{id:'m'}, {id:'m',type:null}, {id:'m',type:'item_reference'}]) {
    await lookup(ref, valid);
    for (const input of [{...ref,phase:0}, {...ref,type:false}, {...ref,type:''}]) {
      await assert.rejects(lookup(input, valid), ResponseStreamProtocolError);
    }
    await assert.rejects(lookup(ref, old), ResponseStreamProtocolError);
  }
});

test('stored append binds approval and redacts only declaration credentials', async () => {
  const decision = { type: 'mcp_approval_response', approval_request_id: 'auth', approve: false };
  const server = { type: 'mcp', server_label: 'docs', server_url: 'https://docs.invalid/mcp' };
  const fn = { type: 'function', name: 'read', parameters: { properties: { headers: {} } } };
  const request = { items: [decision, { type: 'additional_tools', role: 'developer',
    tools: [{ ...server, headers: { 'X-Test': 'fixture' } }, fn] }, { id: 'ref' }] };
  const original = structuredClone(request);
  const tools = [server, { ...fn, strict: null }];
  const reply = { object: 'list', has_more: false, first_id: 'approval', last_id: 'ref',
    data: [{ ...decision, id: 'approval', request_id: 'auth' },
      { ...request.items[1], id: 'new', tools: structuredClone(tools) },
      { ...request.items[1], id: 'ref', tools }] };
  const read = page => recoverStoredWrite({ post: async () => page }, writePath, request, writeOptions());
  assert.deepEqual(await read(reply), reply);
  for (const [i, change] of [[0, { approve: true }], [0, { request_id: 'elsewhere' }],
    [1, { headers: { 'X-Test': 'fixture' } }], [2, { authorization: 'fixture' }]]) {
    const bad = structuredClone(reply);
    Object.assign(i ? bad.data[i].tools[0] : bad.data[i], change);
    await assert.rejects(read(bad), ResponseStreamProtocolError);
  }
  assert.deepEqual(request, original);
});

test('stored compaction trigger checks the embedded item ID', async () => {
  const request = { items: [{ type: 'compaction_trigger' }] };
  for (const opaque of ['q4tc1:seal:q4t1:fixture', 'q4tc1:other:q4t1:fixture', null]) {
    const item = { type: 'compaction', id: 'seal', encrypted_content: opaque };
    const reply = { object: 'list', has_more: false, first_id: 'seal', last_id: 'seal', data: [item] };
    const result = recoverStoredWrite({ post: async () => reply }, writePath, request, writeOptions());
    if (opaque === 'q4tc1:seal:q4t1:fixture') assert.deepEqual(await result, reply);
    else await assert.rejects(result, ResponseStreamProtocolError);
  }
});

function chatReply(metadata) {
  return { object: 'chat.completion', id: 'user_id', created: 42, model: 'fixture', metadata,
    usage: { prompt_tokens: 2, completion_tokens: 1, total_tokens: 3 },
    choices: [{ index: 0, message: { role: 'assistant', content: 'OK' }, finish_reason: 'stop' }] };
}

test('Chat metadata token scores preserve nonzero values without source context', async t => {
  const reply = chatReply(null), alt = {token:'A',bytes:[65],logprob:'#score'};
  reply.choices[0].logprobs = {content:[{...alt,logprob:-0.25,top_logprobs:[alt]}],refusal:null};
  const parse = JSON.parse;
  t.mock.method(JSON,'parse',(text,fn) => parse(text,fn && function(key,value) {
    return fn.call(this,key,value);
  }));
  function lookup(score) {
    const raw = JSON.stringify(reply).replace('"#score"',score);
    return recoverStoredWrite({post:() => compactRequest(JSON.parse(raw),raw)},'/v1/chat/completions/user_id',
      {metadata:null},writeOptions());
  }
  for (const score of ['0e1000001','0e'+'9'.repeat(24),'-0.0e-'+'9'.repeat(24),
    '-5e-324','-0.99999999999999999','-1.5e20']) {
    const data = await lookup(score);
    assert.equal(data.choices[0].logprobs.content[0].top_logprobs[0].logprob,Number(score));
  }
  for (const score of ['1e-400','-1e-400','true','"-1"','1e-30','-1e309',
    '1e-'+'9'.repeat(24),'-1e+'+'9'.repeat(24)])
    await assert.rejects(lookup(score),ResponseStreamProtocolError);
});

test('Chat metadata receipts reject rounded counts and nested token bytes', async t => {
  const path = '/v1/chat/completions/user_id', reply = chatReply(null);
  const alt = {token:'A',bytes:[0],logprob:-0.1234567890123456};
  reply.choices[0].logprobs = {content:[{...alt,top_logprobs:[{...alt,bytes:[65]}]}],refusal:null};
  function lookup(key,token) {
    const raw = JSON.stringify(reply).replace(key,token);
    return recoverStoredWrite({post:() => compactRequest(JSON.parse(raw),raw)},path,{metadata:null},writeOptions());
  }
  for (const fallback of [false,true]) {
    if (fallback) {
      const parse = JSON.parse;
      t.mock.method(JSON,'parse',(text,fn) => parse(text,fn && function(key,value) {
        return fn.call(this,key,value);
      }));
    }
    for (const [key,valid,invalid] of [
      ['"index":0','"index":0e1000001','"index":1e-400'],
      ['"index":0','"index":0.0E+2147483647','"index":0.0E+2147483648'],
      ['"index":0','"index":-0.0e-2147483648','"index":-0e-2147483649'],
      ['"index":0','"index":0.'+'0'.repeat(16382),'"index":0.'+'0'.repeat(16383)],
      ['"created":42','"created":42.'+'0'.repeat(16381),'"created":42.'+'0'.repeat(16382)],
      ['[0]','[0e1000001]','[0e2147483648]'],
      ['"created":42','"created":420e-1','"created":42.000000000000001'],
      ['"prompt_tokens":2','"prompt_tokens":2.00','"prompt_tokens":1.99999999999999999'],
      ['[65]','[65e0]','[65.000000000000001]'],
    ]) {
      assert.deepEqual(await lookup(key, valid),JSON.parse(JSON.stringify(reply).replace(key,valid)));
      await assert.rejects(lookup(key, invalid),ResponseStreamProtocolError);
    }
    await assert.rejects(lookup('"created":42','"created":42,"tools":[{"minimum":0e1000001}]'),
      ResponseStreamProtocolError);
  }
});

test('Chat metadata receipts check citation positions before trusting rounded offsets', async t => {
  const path = '/v1/chat/completions/user_id', body = {metadata:null};
  const reply = chatReply(null);
  reply.choices.push({...structuredClone(reply.choices[0]),index:1});
  reply.choices[1].message.annotations = [{type:'url_citation',url_citation:{
    url:'x:log',title:'',start_index:0,end_index:'#end'}}];
  function lookup(token) {
    const raw = JSON.stringify(reply).replace('"#end"',token);
    return recoverStoredWrite({post:() => compactRequest(JSON.parse(raw),raw)}, path, body, writeOptions());
  }
  for (const fallback of [false,true]) {
    if (fallback) {
      const parse = JSON.parse;
      t.mock.method(JSON, 'parse', (text,fn) => parse(text, fn && function(key,value) {
        return fn.call(this,key,value);
      }));
    }
    for (const token of ['1.0','1e0','0e1000001','-0.0e-2147483648'])
      assert.equal((await lookup(token)).choices.length, 2);
    for (const token of ['1.00000000000000001','1e-400','1e-1000001','0e2147483648'])
      await assert.rejects(lookup(token), ResponseStreamProtocolError);
  }
});

test('Chat metadata lookup checks every choice without mutating the receipt', async () => {
  const path = '/v1/chat/completions/user_id', body = { metadata: { k: 'v' } };
  const reply = chatReply(body.metadata), [choice] = reply.choices;
  for (const patch of [{ choices: [{}] }, { choices: [choice, { index: 1 }] }, { choices: [choice, choice] },
    { choices: [{ ...choice, finish_reason: 'tool_calls' }] }, { model: null },
    { usage: { ...reply.usage, total_tokens: 42 } }, { error: {} }]) {
    let posted = 0;
    const sdk = { post: async () => { posted++; return { ...reply, ...patch }; } };
    await assert.rejects(recoverStoredWrite(sdk, path, body, writeOptions()), ResponseStreamProtocolError);
    assert.equal(posted, 1);
  }
  const unordered = { ...reply, choices: [{ ...choice, index: 1 }, choice] };
  const result = await recoverStoredWrite({ post: async () => unordered }, path, body, writeOptions());
  assert.equal(result, unordered);
  assert.deepEqual(result.choices.map(c => c.index), [1, 0]);
});

test('Chat metadata receipt preserves raw history selection and never falls back', async () => {
  const path = '/v1/chat/completions/user_id', tag = 'ab'.repeat(16);
  const target = path + '?q4t_history_id=' + tag;
  const options = writeOptions();
  const history = { query: 'q4t_history_id', operations: ['metadata_update'], mismatch: 'stored_chat_history_changed' };
  options.capabilities.stored_chat = { history };
  const body = { metadata: { k: 'v' } };
  const reply = chatReply(body.metadata);
  let sent = 0;
  const sdk = { withOptions() { sent++; } };
  const reject = (target, opts) =>
    assert.rejects(recoverStoredWrite(sdk, target, body, opts), ResponseStreamProtocolError);
  for (const q of ['', 'q4t_history_id=', 'q4t_history_id=' + tag.toUpperCase(), 'q4t_history_id=' + tag + '%0a',
    'q4t_history_id=' + tag + '&q4t_history_id=' + tag, 'q4t_history_id=' + tag + '&', 'q4t_history_id=' + tag + '#',
    'q4t_history_id=' + tag + '?', 'extra=' + tag, 'q4t_history_id=%zz', 'q4t_history_id=%2561' + tag.slice(1)])
    await reject(path + '?' + q, options);
  await reject('/v1/conversations/conv_a?q4t_history_id=' + tag, options);
  await reject(target, writeOptions());
  for (const change of [{ query: 'version' }, { mismatch: 'other' }, { operations: 'metadata_update' },
    { operations: ['retrieve'] }]) {
    const bad = structuredClone(options);
    Object.assign(bad.capabilities.stored_chat.history, change);
    await reject(target, bad);
  }
  assert.equal(sent, 0);
  for (const q of ['q4t_history_id=' + tag, '%714t_history_id=%61' + tag.slice(1)]) {
    const calls = [];
    const client = { withOptions: ({ maxRetries }) => {
      assert.equal(maxRetries, 0);
      return { buildURL: route => '/v1' + route, post(route, opts) {
        calls.push([this.buildURL(route), opts.body, opts.maxRetries]);
        return reply;
      } };
    } };
    assert.deepEqual(await recoverStoredWrite(client, path + '?' + q, body, options), reply);
    assert.deepEqual(calls, [[path + '?' + q, { ...body, q4t_replay_only: true }, 0]]);
    assert.equal(client.buildURL, undefined);
  }
});

test('foreground JSON GET preserves the original and checked prefix', async () => {
  const auth = {scope:'turns',key:Buffer.alloc(32,'q')};
  for (const body of [{input:'Q'},{input:'Q',stream:false},{input:'Q',stream:null}]) {
    const original = {...body}, cursor = new ResponseStreamCursor('resp_a'), gets = [];
    const client = {responses:{retrieve(id,query){ gets.push([id,query]); throw Error('lost'); }}};
    for (const bad of [{...body,background:true},{...body,store:false},{...body,stream_options:{}}]) {
      await assert.rejects(resumeStoredResponse(client,bad,{cursor}),ResponseStreamProtocolError);
    }
    assert.equal(gets.length,0);
    await assert.rejects(resumeStoredResponse(client,body,{cursor}),/lost/);
    const start = {type:'response.created',sequence_number:0,response:{id:'resp_a'}};
    await assert.rejects(readResponseTerminal([start],{cursor,request:body}),/before a terminal/);
    const saved = ResponseStreamCursor.fromCheckpoint(cursor.checkpoint(auth),{...auth,responseId:'resp_a'});
    await assert.rejects(resumeStoredResponse(client,body,{cursor:saved}),/lost/);
    assert.deepEqual(gets,[['resp_a',{stream:true}],['resp_a',{stream:true,starting_after:0}]]);
    assert.deepEqual(body,original);
    assert.equal(saved.sequence_number,0);
  }
});

test('resume uses one trusted unfinished cursor and never resends the body', async () => {
  const body = {stream:true, input:'Q'};
  const cursor = new ResponseStreamCursor('resp_a', 0);
  const finished = new ResponseStreamCursor('resp_a');
  await readResponseTerminal([{type:'response.completed', sequence_number:0,
    response:{object:'response', id:'resp_a', status:'completed', output:[]}}], {cursor:finished});
  const calls = [];
  const client = {responses: {retrieve(...args) { calls.push(args); throw Error('lost'); }}};
  for (const params of [{}, {cursor: {}}, {cursor: finished}, {cursor: new ResponseStreamCursor()},
    {cursor: new ResponseStreamCursor('resp_a?beta=true')}, {cursor, responseId: 'resp_b'},
    {cursor, beta: 'true'}, {cursor, multiAgent: 1}, {cursor, retrievalInclude: ['unknown']}]) {
    await assert.rejects(resumeStoredResponse(client, body, params), ResponseStreamProtocolError);
  }
  await assert.rejects(resumeStoredResponse(client, {stream:false}, {cursor}), ResponseStreamProtocolError);
  assert.equal(calls.length, 0);
  await assert.rejects(resumeStoredResponse(client, body, {cursor, beta:true}), /lost/);
  assert.deepEqual(calls, [['resp_a', {stream:true, starting_after:0, beta:'true'},
    {maxRetries:0, signal:undefined, fetchOptions:{redirect:'error'},headers:{'OpenAI-Beta':null}}]]);
  assert.equal(cursor.sequence_number, 0);
  assert.equal(cursor.terminal, false);
});

test('cancel an ambiguous event before reading a later chunk or advancing the cursor', async () => {
  const cursor = new ResponseStreamCursor('resp_bound', 0);
  let pulls = 0, cancelled = 0, calls = 0;
  const body = new ReadableStream({
    pull(controller) {
      assert.equal(++pulls, 1);
      controller.enqueue(Buffer.from('data: {"type":"response.in_progress","sequence_number":0,' +
        '"sequence_number":1,"response":{"id":"resp_bound"}}\r\n\r\n'));
    },
    cancel() { cancelled++; },
  }, {highWaterMark:0});
  const response = new Response(body, {headers:{'content-type':'text/event-stream'}});
  const client = {responses: {retrieve() {
    calls++;
    return {
      responsePromise: Promise.resolve({response}),
      asResponse:async () => response,
      then(resolve) { this.responsePromise.then(({response}) => resolve(response.body)); },
    };
  }}};
  await assert.rejects(resumeStoredResponse(client, {
    model:'q4t', background:true, stream:true, input:'test',
  }, {cursor}), error => error instanceof ResponseStreamProtocolError && error.response_id === 'resp_bound');
  assert.deepEqual([calls, pulls, cancelled], [1, 1, 1]);
  assert.equal(body.locked, false);
  assert.equal(cursor.sequence_number, 0);
  assert.equal(cursor.terminal, false);
});

test('recovery checks exact positions before forwarding bytes to the SDK', async () => {
  const refs = [['file_citation','index'], ['file_path','index'],
    ['url_citation','start_index'], ['url_citation','end_index'],
    ['container_file_citation','start_index'], ['container_file_citation','end_index']];
  const events = refs.map(([type,key]) => ({
    type:'response.output_text.annotation.added', annotation:{type,[key]:'number'},
  }));
  for (const [tag,key] of [['output_item.done','output_index'], ['output_text.delta','content_index'],
    ['reasoning_summary_text.done','summary_index'], ['reasoning_summary_part.added','summary_index'],
    ['output_text.annotation.added','annotation_index'], ['function_call_arguments.delta','output_index'],
    ['file_search_call.searching','output_index'], ['shell_call_command.added','command_index'],
    ['shell_call_output_content.done','command_index']]) events.push({type:'response.' + tag,[key]:'number'});
  async function check(event, token, valid) {
    const wire = 'data: ' + JSON.stringify(event).replaceAll('"number"', token) + '\n\n';
    const response = new Response(wire, {headers:{'content-type':'text/event-stream'}});
    let forwarded = null;
    const client = {responses:{retrieve:() => ({
      responsePromise:Promise.resolve({response}),
      asResponse:async () => response,
      then(resolve,reject) {
        this.responsePromise.then(async ({response}) => {
          forwarded = await response.text();
          return [];
        }).then(resolve,reject);
      },
    })}};
    const cursor = new ResponseStreamCursor('resp_a',8);
    // The probe never yields a terminal, even if it received the record.
    await assert.rejects(resumeStoredResponse(client, {input:'Q',stream:true}, {cursor}),
      e => e instanceof ResponseStreamProtocolError && e.response_id === 'resp_a');
    assert.equal(forwarded, valid ? wire : null);
    assert.equal(cursor.sequence_number, 8);
  }
  for (const event of events) {
    for (const token of ['0e-1','2.00','2e0','9007199254740991']) await check(event, token, true);
    for (const token of ['1e-400','2.00000000000000001','9007199254740992','-1','"2"','false']) {
      await check(event, token, false);
    }
  }
  await check({type:'response.vendor', output_index:'number', annotation_index:'number'}, '1e-400', true);
});

test('recovery checks error fields and positions before SDK conversion', async () => {
  const request = {model:'q4t',stream:true,input:'test'};
  const msg = {type:'error',message:'read the original',sequence_number:9};
  for (const [patch,valid] of [[{},true],[{sequence_number:8},true],[{code:null,param:'part'},true],
    [{code:[]},false],[{param:false},false],[{message:7},false],[{message:undefined},false],
    [{type:undefined},false],[{type:undefined,error:{message:'conflict'}},false],
    [{sequence_number:undefined},false],[{sequence_number:7},false],[{sequence_number:10},false],
    [{error:{message:'different'}},false]]) {
    const data = JSON.stringify({...msg,...patch});
    const wire = 'event: error\ndata: ' + data + '\n\n';
    const response = new Response(wire,{headers:{'content-type':'text/event-stream'}});
    let seen = 0;
    const client = {responses:{retrieve() {
      return {
        responsePromise:Promise.resolve({response}),
        asResponse:async () => response,
        then(resolve,reject) {
          this.responsePromise.then(({response}) => (async function* () {
            for await (const chunk of response.body) {
              assert.equal(Buffer.from(chunk).toString(),wire);
              seen++;
              yield JSON.parse(data);
            }
          })()).then(resolve,reject);
        },
      };
    }}};
    const cursor = new ResponseStreamCursor('resp_a',8);
    await assert.rejects(resumeStoredResponse(client, request, {cursor}),
      err => err instanceof (valid ? ResponseStreamError : ResponseStreamProtocolError) && err.response_id === 'resp_a');
    assert.equal(seen,Number(valid));
    assert.equal(cursor.sequence_number,8);
    assert.equal(cursor.terminal,false);
  }
});

test('check data after a recovery end marker even if the SDK stops at that marker', async () => {
  const done = 'event: message\r\ndata: [DONE]\r\n\r\n';
  for (const tail of [done, 'data: {"type":"error"}\n\n', 'data: {}\n', 'event: error\n\n']) {
    const raw = done + ': heartbeat\n\nretry: 10\n\n' + tail;
    const response = new Response(raw, {headers:{'content-type':'text/event-stream'}});
    let early = false;
    const client = {responses: {retrieve() {
      return {
        responsePromise: Promise.resolve({response}),
        asResponse:async () => response,
        then(resolve, reject) {
          this.responsePromise.then(async ({response}) => {
            for await (const chunk of response.body) {
              if (Buffer.from(chunk).includes('[DONE]')) {
                early = true;
                break;
              }
            }
            throw new Error('Expected a protocol error before EOF');
          }).then(resolve, reject);
        },
      };
    }}};
    const cursor = new ResponseStreamCursor('resp_bound', 1);
    await assert.rejects(resumeStoredResponse(client, {
      model:'q4t', background:true, stream:true, input:'test',
    }, {cursor}), error => error instanceof ResponseStreamProtocolError && error.response_id === 'resp_bound');
    assert.equal(early, false);
    assert.equal(cursor.sequence_number, 1);
    assert.equal(cursor.terminal, false);
  }
});

test('normal SDK iterator completion cannot hide an abort or early return', async () => {
  for (const mode of ['transport', 'signal', 'early']) {
    const abort = new AbortController();
    const reason = new DOMException('cancelled', 'AbortError');
    const body = new ReadableStream({
      pull(controller) {
        if (mode === 'transport') controller.error(reason);
        else controller.close();
      },
    }, {highWaterMark:0});
    const response = new Response(body, {headers:{'content-type':'text/event-stream'}});
    const client = {responses:{retrieve(id,query,options) {
      assert.equal(options.signal, abort.signal);
      return {
        responsePromise:Promise.resolve({response}),
        asResponse:async () => response,
        then(resolve, reject) {
          this.responsePromise.then(({response}) => (async function* () {
            if (mode === 'early') return;
            try {
              await response.text();
              if (mode === 'signal') abort.abort(reason);
            } catch (error) {
              if (error !== reason) throw error;
            }
          })()).then(resolve,reject);
        },
      };
    }}};
    const cursor = new ResponseStreamCursor('resp_bound',1);
    await assert.rejects(resumeStoredResponse(client, {
      model:'q4t',background:true,stream:true,input:'test',
    }, {cursor, signal:abort.signal}), error => mode === 'early' ?
      error instanceof ResponseStreamProtocolError && error.message.includes('Incomplete recovery transport') :
      error === reason);
    assert.equal(body.locked, false);
    assert.equal(cursor.sequence_number, 1);
    assert.equal(cursor.terminal, false);
  }
});

test('recovery checks HTTP and duplicate members before parsing the SDK object', async () => {
  const source = { model: 'q4t', background: true, input: 'test' };
  const settings = { responseId: 'resp_bound' };
  for (const [status, headers, body] of [
    [202, {}, '{}'], [206, {}, '{}'], [200, {'content-range':'bytes 0-1/2'}, '{}'],
    [200, {'content-length':'1'}, '{}'], [200, {'content-type':'text/plain'}, '{}'],
    [200, {'content-length':'2', 'transfer-encoding':'chunked'}, '{}'],
    [200, {}, '{"id":0,"\\u0069d":1}'], [200, {}, '{"o":[{"x":0,"x":1}]}'],
    [200, {}, new Uint8Array([255])], [200, {}, '[]'], [200, {}, '{"n": NaN}'],
  ]) {
    let parsed = false;
    const raw = new Response(body, {status, headers:{'content-type':'application/json', ...headers}});
    const client = { responses: { retrieve() {
      return { asResponse:async () => raw, then(resolve) { parsed = true; resolve({}); } };
    } } };
    await assert.rejects(retrieveStoredResponse(client, source, settings),
      error => error instanceof ResponseStreamProtocolError && error.response_id === settings.responseId);
    assert.equal(parsed, false);
    assert.equal(raw.bodyUsed, true);
  }
});

test('workload identity cannot refresh and resend a cancellation', async () => {
  const failure = new Error('first 401'), calls = [];
  const signal = new AbortController().signal;
  const client = Object.freeze({ _workloadIdentityAuth: {}, responses: {
    async cancel(id, options) { calls.push({ id, options }); throw failure; },
  } });
  await assert.rejects(cancelBackgroundResponse(client, { model: 'q4t', background: true, input: 'test' },
    { responseId: 'resp_x', signal }), error => error === failure);
  assert.deepEqual(calls, [{ id: 'resp_x', options: { maxRetries: 0, signal, fetchOptions: { redirect: 'error' },
    headers:{'OpenAI-Beta':null}, __metadata: { workloadIdentityTokenRefreshed: true } } }]);
});

test('the recovery query is isolated while the SDK prepares its URL', async () => {
  const defaults = {};
  const provider = async () => 'fixture';
  const calls = [];
  const sdk = {
    _options:{defaultQuery:defaults,apiKey:provider},
    apiKey:'stale',
    buildHeaders() {},
    buildURL() { return 'https://fixture.invalid/v1/responses/resp_a'; },
    withOptions({apiKey}) {
      assert.equal(apiKey,provider);
      return Object.create(this);
    },
    get responses() {
      return {retrieve:async (id,query) => {
        await Promise.resolve();
        calls.push({id,query:{...this._options.defaultQuery,...query}});
        throw Error('lost');
      }};
    },
  };
  const request = retrieveStoredResponse(sdk,{input:'Q'},
    {responseId:'resp_a',retrievalInclude:['web_search_call.results']});
  defaults.beta = 'true';
  await assert.rejects(request,/lost/);
  assert.deepEqual(calls,[{id:'resp_a',query:{include:['web_search_call.results']}}]);
  assert.deepEqual(sdk._options.defaultQuery,{beta:'true'});
});

test('beta routes keep the SDK options separate from the body and projection', async () => {
  const body = { background: true, input: 'Q' };
  const known = { responseId: 'resp_a' };
  const projection = ['web_search_call.results'];
  for (const [fn, params] of [[recoverStoredResponse, lookup],
    [retrieveStoredResponse, {...known, retrievalInclude: projection}], [cancelBackgroundResponse, known]]) {
    for (const [request, beta] of [[body, 1], [body, 'true'], [body, null],
      [{...body, beta: true}, false], [{...body, betas: []}, true]]) {
      await assert.rejects(fn({}, request, {...params, beta}), ResponseStreamProtocolError);
    }
    for (const named of [true, false]) {
      const calls = [];
      const send = (...args) => { calls.push(args); throw Error('lost'); };
      const responses = {create: send, retrieve: send, cancel: send};
      const client = named ? {beta: {responses}} : {responses};
      const signal = new AbortController().signal;
      await assert.rejects(fn(client, body, {...params, beta: true, multiAgent: true, signal}), /lost/);
      assert.equal(calls.length, 1);
      const options = calls[0].pop();
      assert.equal(options.signal, signal);
      assert.equal(options.headers['OpenAI-Beta'], 'responses_multi_agent=v1');
      assert.equal(options.maxRetries, 0);
      assert.equal(options.fetchOptions.redirect, 'error');
      assert.deepEqual(options.query, named || fn === retrieveStoredResponse ? undefined : {beta: 'true'});
      if (fn === retrieveStoredResponse) {
        assert.deepEqual(calls[0], ['resp_a', {include: projection, ...(named ? {} : {beta: 'true'})}]);
      } else if (fn === cancelBackgroundResponse) {
        assert.deepEqual(calls[0], named ? ['resp_a', {}] : ['resp_a']);
      } else {
        assert.deepEqual(calls[0], [{...body, q4t_replay_only: true}]);
      }
    }
  }
});

test('fetch defaults cannot replace a marked request or its cancellation signal', async () => {
  const body = { background: true, input: 'Q' };
  const params = { responseId: 'resp_a' };
  for (const key of ['method', 'headers', 'body', 'signal']) {
    const stop = () => assert.fail('unexpected transport call');
    const client = { fetchOptions: { [key]: undefined }, post: stop,
      responses: { create: stop, retrieve: stop, cancel: stop } };
    const expected = { name: ResponseStreamProtocolError.name, message: /fetch override/ };
    await assert.rejects(recoverStoredWrite(client, writePath, {items: []}, writeOptions()), expected);
    await assert.rejects(recoverStoredResponse(client, body, lookup), expected);
    await assert.rejects(retrieveStoredResponse(client, body, params), expected);
    await assert.rejects(cancelBackgroundResponse(client, body, params), expected);
  }
});

test('reject operation defaults on normal and beta lookup and cancel', async () => {
  for (const name of ['IDEMPOTENCY-key', 'x-stainless-retry-count']) {
    const client = {_options:{defaultHeaders:new Headers([[name,'7']])}};
    const body = {input:'Q',background:true};
    for (const beta of [false,true]) {
      const bad = {name:ResponseStreamProtocolError.name,message:/operation headers/};
      await assert.rejects(recoverStoredResponse(client,body,{...lookup,beta}),bad);
      await assert.rejects(cancelBackgroundResponse(client,body,{responseId:'resp_a',beta}),bad);
    }
  }
});

test('original tool choice blocks all IO', async () => {
  const client = new Proxy({}, {get() { assert.fail('unexpected SDK access'); }});
  const fn = {type:'function',name:'read'};
  const docs = {type:'namespace',name:'docs',tools:[fn],description:'Docs'};
  const server = {type:'mcp',server_label:'docs',allowed_tools:['title']};
  const request = {input:'read',tools:[docs,server],background:true};
  const group = {type:'allowed_tools',mode:'auto',tools:[fn]};
  const mcp = {type:'mcp',server_label:'docs'}, title = {...mcp,name:'title'};
  const web = {type:'web_search'};
  for (const tool_choice of [null,'sometimes',{},{...group,tools:[]},{...group,mode:'bad'},
    {...group,extra:null},{...group,tools:[fn,{...fn,name:'docs.read'}]},{...group,tools:[fn,group]},
    {...fn,description:null},{...fn,name:'wrong'},{...fn,type:'custom'},{...group,tools:[mcp,title]},
    {...mcp,name:'private'},{...mcp,server_label:'other'},{...title,extra:0},{type:'shell'},web]) {
    const body = {...request,tool_choice};
    for (const method of [retrieveStoredResponse,cancelBackgroundResponse,recoverStoredResponse]) {
      const flags = method === recoverStoredResponse ? lookup : {responseId:'resp_a'};
      await assert.rejects(method(client,body,flags),ResponseStreamProtocolError);
    }
    const saved = new ResponseStreamCursor('resp_a',2);
    await assert.rejects(resumeStoredResponse(client,{...body,stream:true},{cursor:saved}),ResponseStreamProtocolError);
    assert.deepEqual([saved.sequence_number,saved.terminal],[2,false]);
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal([null],{request:body,cursor}),ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number,null);
  }
  const response = {id:'resp_a',object:'response',status:'completed',background:true,output:[]};
  for (const tool_choice of [group,{...group,tools:[{...fn,name:'docs.read'},title]},
    {...group,tools:[{...mcp,name:null}]}])
    assert.equal(readResponseResource(response,{request:{...request,tool_choice}}),response);
  const previous_response_id = 'resp_p';
  const inherited = {...request,previous_response_id,tool_choice:{...group,tools:[web]}};
  const prior = {...response,previous_response_id}, toolHistory = {inherited:{previous_response_id,items:[]}};
  assert.equal(readResponseResource(prior,{request:inherited}),prior);
  assert.throws(() => readResponseResource(prior,{request:inherited,toolHistory}),ResponseStreamProtocolError);
  toolHistory.inherited.items.push({type:'additional_tools',id:'d',role:'developer',tools:[web]});
  assert.equal(readResponseResource(prior,{request:inherited,toolHistory}),prior);
});

test('original tool choice at MCP bounds and missing history', async () => {
  const client = new Proxy({}, {get() { assert.fail('unexpected SDK access'); }});
  const server = {type:'mcp',server_label:'docs',server_url:'https://example.test/mcp'};
  const mcp = {type:'mcp',server_label:'docs'}, group = {type:'allowed_tools',mode:'auto',tools:[mcp]};
  const body = {input:'go',tools:[server],background:true};
  const cases = [], previous_response_id = 'resp_p', limit = 'é'.repeat(128);
  for (const allowed_tools of [[],{tool_names:[]}]) for (const tool_choice of [mcp,group,'required'])
    cases.push({...body,tools:[{...server,allowed_tools}],tool_choice});
  for (const edit of [{name:limit+'x'},{server_label:limit+'x'}])
    cases.push({...body,previous_response_id,tool_choice:{...mcp,...edit}});
  for (const invalid of cases) {
    for (const method of [retrieveStoredResponse,cancelBackgroundResponse])
      await assert.rejects(method(client,invalid,{responseId:'resp_a'}),ResponseStreamProtocolError);
  }
  const reply = {id:'resp_a',object:'response',background:true,status:'completed',output:[]};
  const valid = {...body,tools:[{...server,server_label:limit}],
    tool_choice:{...group,tools:[{...mcp,server_label:limit,name:limit}]}};
  assert.equal(readResponseResource(reply,{request:valid}),reply);
  const web = {type:'web_search'}, prior = {...reply,previous_response_id};
  for (const tool_choice of ['required',web,{...group,mode:'required',tools:[web]}]) {
    const request = {...body,tools:[web],previous_response_id,tool_choice};
    assert.throws(() => readResponseResource(prior,{request}),/Required/);
    const interrupted = {...prior,status:'incomplete'};
    assert.equal(readResponseResource(interrupted,{request}),interrupted);
    const warm = {...request,prompt_cache_options:{prewarm:true}};
    assert.equal(readResponseResource(prior,{request:warm}),prior);
  }
});

test('hosted agent names check the effective directory', async () => {
  const client = new Proxy({}, {get() { assert.fail('unexpected SDK access'); }});
  const response = {id:'resp_a',object:'response',status:'completed',background:true,output:[]};
  const multi_agent = {enabled:true,max_concurrent_subagents:0};
  for (const action of ['list_agents','spawn_agent','wait_agent','send_message','followup_task','interrupt_agent']) {
    const name = 'multi_agent_' + action;
    const tool = {type:'function',name};
    const request = {input:'read',tools:[tool],multi_agent,background:true,tool_choice:'none'};
    for (const method of [retrieveStoredResponse,cancelBackgroundResponse,recoverStoredResponse]) {
      const flags = method === recoverStoredResponse ? lookup : {responseId:'resp_a'};
      for (const beta of [true,false])
        await assert.rejects(method(client,request,{...flags,beta,multiAgent:true}), /hosted agent tool/);
    }
    const saved = new ResponseStreamCursor('resp_a',2);
    await assert.rejects(resumeStoredResponse(client,{...request,stream:true},{cursor:saved,multiAgent:true}),
      /hosted agent tool/);
    assert.deepEqual([saved.sequence_number,saved.terminal],[2,false]);
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal([], {request,cursor}), /hosted agent tool/);
    assert.equal(cursor.sequence_number,null);
    assert.equal(cursor.terminal,false);
    const call = {id:'f',type:'function_call',name,call_id:'c',arguments:'{}'};
    assert.throws(() => responseClientCalls({...response,output:[call]},
      {request:{...request,tool_choice:'auto'}}), /hosted agent tool/);
    const replace = {type:'additional_tools',role:'developer',id:'old',tools:[{type:'custom',name}]};
    const toolHistory = {inherited:{conversation:'c',items:[replace]}};
    const resource = {...response,conversation:{id:'c'}};
    const current = {...request,conversation:'c'};
    assert.equal(readResponseResource(resource,{request:current,toolHistory}),resource);
    replace.tools = [tool];
    await assert.rejects(retrieveStoredResponse(client,{...current,tools:[]},
      {toolHistory,multiAgent:true,responseId:'resp_a'}), /hosted agent tool/);
  }
  const custom = {type:'custom',name:'multi_agent_list_agents'};
  const base = {input:'read',background:true,multi_agent};
  for (const choice of [{},{tool_choice:'auto'},{tool_choice:'required'}])
    assert.throws(() => readResponseResource(response,{request:{...base,tools:[custom],...choice}}),
      /hosted agent tool/);
  for (const update of [{tools:[custom],tool_choice:'none'},
        {tools:[{type:'namespace',name:'docs',description:'Docs',tools:[custom]}]}])
    assert.equal(readResponseResource(response,{request:{...base,...update}}),response);
  for (const [extra,limit] of [[{},122],[{session:'managed'},120]]) {
    const tools = Array.from({length:limit},(_,i) => ({type:'function',name:'t'+i}));
    const request = {...base,tools,...extra};
    assert.equal(readResponseResource(response,{request}),response);
    tools.push({type:'custom',name:'end'});
    assert.throws(() => readResponseResource(response,{request}),/capacity/);
    assert.equal(readResponseResource(response,{request:{...request,tool_choice:'none'}}),response);
  }
  for (const name of ['multi_agent_resume_subagent','multi_agent_close_subagent']) {
    const request = {input:'read',tools:[{type:'function',name}],multi_agent,background:true};
    assert.equal(readResponseResource(response,{request}),response);
    for (const key of ['agent','session'])
      assert.throws(() => readResponseResource(response,{request:{...request,[key]:'managed'}}), /hosted agent tool/);
  }
});

test('agent configuration checks the operation before access', async () => {
  const client = new Proxy({}, {get() { assert.fail('unexpected SDK access'); }});
  const ok = [null,{enabled:false},{enabled:true},{enabled:false,max_concurrent_subagents:0},
    {enabled:true,max_concurrent_subagents:1.0},{enabled:true,max_concurrent_subagents:2**54}];
  const invalid = [true,[],{},{enabled:1},{enabled:true,other:null},
    ...[null,true,'1',-1,0.5,Infinity].map(n => ({enabled:false,max_concurrent_subagents:n}))];
  const response = {id:'resp_a',object:'response',output:[],status:'completed',background:true};
  for (const multi_agent of [...ok,...invalid]) {
    const request = {input:'read',background:true,multi_agent};
    for (const method of [retrieveStoredResponse,cancelBackgroundResponse,recoverStoredResponse]) {
      const flags = method === recoverStoredResponse ? lookup : {responseId:'resp_a'};
      await assert.rejects(method(client,request,{...flags,beta:true,multiAgent:invalid.includes(multi_agent)}),
        ResponseStreamProtocolError);
    }
    if (invalid.includes(multi_agent)) {
      assert.throws(() => readResponseResource(response,{request}),ResponseStreamProtocolError);
    } else {
      assert.equal(readResponseResource(response,{request}),response);
      const echo = {...response,multi_agent};
      assert.equal(readResponseResource(echo,{request}),echo);
      for (const change of [{enabled:1},{enabled:true,max_concurrent_subagents:3}])
        assert.throws(() => readResponseResource({...response,multi_agent:change},{request}),ResponseStreamProtocolError);
    }
  }
});

test('recovery never inherits a multi-agent selector or consumes header iterators', async () => {
  const pair = ['OPENAI-beta', 'responses_multi_agent=v1'];
  const once = [pair].values();
  const cursor = new ResponseStreamCursor('resp_a', 0);
  const body = {background:true, input:'Q'};
  for (const defaultHeaders of [[pair],Object.fromEntries([pair]),new Headers([pair]),new Map([pair]),
    {values:new Headers([pair]),nulls:new Set()},Object.assign(new Map(),Object.fromEntries([pair])),once]) {
    const client = {_options:{defaultHeaders}};
    for (const beta of [false,true]) {
      const opts = {beta, responseId:'resp_a'};
      const bad = {name:ResponseStreamProtocolError.name,message:/OpenAI-Beta/};
      await assert.rejects(recoverStoredResponse(client,body,{...lookup,beta}),bad);
      await assert.rejects(retrieveStoredResponse(client,body,{...opts,multiAgent:true}),bad);
      await assert.rejects(cancelBackgroundResponse(client,body,opts),bad);
      await assert.rejects(resumeStoredResponse(client,{input:'Q',stream:true},{beta,cursor}),bad);
    }
  }
  assert.equal(cursor.sequence_number,0);
  assert.deepEqual(once.next().value,pair);
});

test('no implicit query or fragment on Responses lookup, retrieval or cancel', async () => {
  const body = { background: true, input: 'Q' };
  const params = { responseId: 'resp_a' };
  for (const suffix of ['?include%5B%5D=reasoning.encrypted_content', '?stream=true', '#extra']) {
    let sent = 0;
    const send = () => { sent++; };
    const client = {
      baseURL: 'https://q4t.invalid/gateway/v1',
      buildURL(path, query) {
        assert.deepEqual(query, {});
        return this.baseURL + path + suffix;
      },
      responses: { retrieve: send, cancel: send, create: send },
    };
    const expected = { name: ResponseStreamProtocolError.name, message: /Unexpected SDK query/ };
    await assert.rejects(recoverStoredResponse(client, body, lookup), expected);
    await assert.rejects(recoverStoredResponse(client, { stream: true, input: 'Q' }, lookup), expected);
    await assert.rejects(retrieveStoredResponse(client, body, {
      ...params, retrievalInclude: ['web_search_call.results'],
    }), expected);
    await assert.rejects(cancelBackgroundResponse(client, body, params), expected);
    assert.equal(sent, 0);
  }
});

test('queryless receipts reject SDK defaults before transport without changing the caller', async () => {
  for (const suffix of ['?extra=1', '#fragment', '?q4t_history_id=' + 'b'.repeat(32)]) {
    let sent = 0;
    const sdk = {
      buildURL(path) { return 'https://q4t.invalid/gateway/v1' + path + suffix; },
      withOptions() { return { ...this }; },
      post(path) { this.buildURL(path); sent++; },
    };
    const original = sdk.buildURL;
    for (const [path, body] of [[receiptPaths[0], {}], [receiptPaths[0] + '/conv_a', { metadata: {} }],
      [writePath, { items: [] }], ['/v1/chat/completions/user_id', { metadata: null }]]) {
      await assert.rejects(recoverStoredWrite(sdk, path, body, writeOptions()),
        { name: ResponseStreamProtocolError.name, message: /Unexpected SDK query/ });
    }
    assert.equal(sent, 0);
    assert.equal(sdk.buildURL, original);
  }
});

test('stored write preserves null Chat metadata and conversation normalization', async () => {
  for (const [path, body, reply] of [
    [receiptPaths[0], {}, { object: 'conversation', id: 'conv_a', created_at: 42, metadata: {} }],
    [receiptPaths[0] + '/conv_a', { metadata: null },
      { object: 'conversation', id: 'conv_a', created_at: 42, metadata: {} }],
    ['/v1/chat/completions/user_id', { metadata: null },
      chatReply(null)],
    [writePath, { items: [] }, { object: 'list', first_id: '', last_id: '', has_more: false, data: [] }],
  ]) {
    const result = await recoverStoredWrite({ post: async () => reply }, path, body, writeOptions());
    assert.deepEqual(result, reply);
  }
});

test('known ID rejects unsafe requests before GET', async () => {
  let sent = 0;
  const client = { responses: { retrieve: () => { sent++; } } };
  for (const responseId of [null, 'resp_', 'wrong', 'resp_a/path', 'resp_a?stream=true', 'resp_X\n',
    'resp_' + 'x'.repeat(124)]) {
    await assert.rejects(retrieveStoredResponse(client, {}, { responseId }), ResponseStreamProtocolError);
  }
  for (const opts of [{multiAgent: 1}, {retrievalInclude: 'url'}, {retrievalInclude: ['bad']},
    {retrievalInclude: [{}]}, {retrievalInclude: Array(1)}]) {
    await assert.rejects(retrieveStoredResponse(client, {}, {responseId: 'resp_a', ...opts}), ResponseStreamProtocolError);
  }
  for (const body of [{store: false}, {extra_query: {}}, {q4t_replay_only: true}]) {
    await assert.rejects(retrieveStoredResponse(client, body, {responseId: 'resp_a'}), ResponseStreamProtocolError);
  }
  assert.equal(sent, 0);
});

test('cancellation validates the background request and ID before contacting the SDK', async () => {
  let sent = 0;
  const client = { responses: { cancel() { sent++; } } };
  for (const responseId of [null, 'resp_', 'resp_x/extra', 'x', 'resp_x\n']) {
    await assert.rejects(cancelBackgroundResponse(client, {background: true}, {responseId}),
      ResponseStreamProtocolError);
  }
  for (const request of [{}, {background: 1}, {background: false}, {background: true, store: false},
    {background: true, include: 'file_search_call.results'}, {background: true, top_logprobs: 21},
    {background: true, model: ''}, {background: true, extra_headers: {}},
    {background: true, conversation: 'conv_a', previous_response_id: 'resp_b'}]) {
    await assert.rejects(cancelBackgroundResponse(client, request, {responseId: 'resp_a'}),
      ResponseStreamProtocolError);
  }
  await assert.rejects(cancelBackgroundResponse(client, {background: true},
    {responseId: 'resp_a', multiAgent: 1}), ResponseStreamProtocolError);
  assert.equal(sent, 0);
});

test('cancellation returns a checked snapshot or the original error without a followup', async () => {
  const signal = new AbortController().signal;
  const lost = new Error('disconnected');
  for (const [edit, failure] of [[{}, null], [{id: 'resp_other'}, ResponseStreamProtocolError],
    [{metadata: {job: 'wrong'}}, ResponseStreamProtocolError], [{store: false}, ResponseStreamProtocolError],
    [{status: 'in_progress'}, ResponsePending], [{}, lost]]) {
    const request = {input: 'Q', background: true, stream: true, metadata: {job: 'one'},
      multi_agent:failure ? null : {enabled:false}};
    const snapshot = {id: 'resp_a', object: 'response', status: 'cancelled', store: true,
      background: true, output: [], metadata: {job: 'one'}, ...edit};
    let sent = 0;
    const client = { responses: { cancel: async (...args) => {
      assert.equal(++sent, 1);
      assert.deepEqual(args, ['resp_a', {maxRetries: 0, signal, fetchOptions: {redirect: 'error'},
        headers: {'OpenAI-Beta': 'responses_multi_agent=v1'}}]);
      request.metadata.job = 'changed';
      if (failure === lost) throw lost;
      return snapshot;
    }} };
    const result = cancelBackgroundResponse(client, request, {responseId: 'resp_a', multiAgent: true, signal});
    if (failure) await assert.rejects(result, failure === lost ? e => e === lost : failure);
    else assert.equal(await result, snapshot);
    assert.equal(sent, 1);
  }
});

test('stored response settings and counts retain their wire values', async () => {
  const read = (token, config = {}) => {
    const raw = '{"object":"response","id":"resp_a","store":true,"background":true,' +
      '"metadata":{},"status":"cancelled","output":[],' + token + '}';
    const client = {responses:{retrieve:() => compactRequest(JSON.parse(raw), raw)}};
    return retrieveStoredResponse(client,{input:'Q',background:true,...config},{responseId:'resp_a',multiAgent:true});
  };
  for (const [token,n,valid] of [['1.00',1,true],['1.00000000000000001',1,false],['1e-400',0,false]]) {
    const lookup = read('"multi_agent":{"enabled":true,"max_concurrent_subagents":'+token+'}',
      {multi_agent:{enabled:true,max_concurrent_subagents:n}});
    if (valid) assert.equal((await lookup).status,'cancelled');
    else await assert.rejects(lookup,ResponseStreamProtocolError);
  }
  for (const value of ['"temperature":0.69999999999999996', '"temperature":2.9802322387695312e-8',
    '"max_output_tokens":32.0', '"top_p":1e0', '"completed_at":null']) {
    assert.equal((await read(value)).status,'cancelled');
  }
  for (const value of ['"temperature":2.9802322387695313e-8', '"temperature":1e-400',
    '"max_output_tokens":32.000000000000001', '"top_p":1.1', '"top_logprobs":false',
    '"max_output_tokens":0', '"top_logprobs":1e-400', '"top_p":"1"',
    '"q4t_moderation_usage":{"model_steps":1e-400}']) {
    await assert.rejects(read(value),ResponseStreamProtocolError);
  }
});

test('one known-ID GET pins the context, projection and cancellation signal', async () => {
  const request = { background: true, stream: true, metadata: {job: 'one'}, input: 'Q' };
  const signal = new AbortController().signal;
  let sent = 0;
  const client = { responses: { retrieve: async (id, query, options) => {
    assert.equal(++sent, 1);
    assert.equal(id, 'resp_a');
    assert.deepEqual(query, {include: ['file_search_call.results']});
    assert.deepEqual(options.headers, {'OpenAI-Beta': 'responses_multi_agent=v1'});
    assert.equal(options.maxRetries, 0);
    assert.equal(options.fetchOptions.redirect, 'error');
    assert.equal(options.signal, signal);
    request.metadata.job = 'changed';
    return { id, object: 'response', background: true, store: true, status: 'in_progress',
      output: [], metadata: {job: 'one'} };
  } } };
  await assert.rejects(retrieveStoredResponse(client, request, { responseId: 'resp_a', multiAgent: true,
    signal, retrievalInclude: Array(2).fill('file_search_call.results') }),
  e => e instanceof ResponsePending && e.response_id === 'resp_a' && e.status === 'in_progress');
  assert.equal(sent, 1);
});

test('pending recovery checks frozen history before handing out a polling ID', async () => {
  for (const byKey of [true, false]) {
    for (const status of ['queued','in_progress']) {
      for (const scenario of [null,'history','previous','approval','valid_turn','foreign_turn']) {
        const conflict = scenario === 'valid_turn' ? null : scenario;
        const rid = conflict === 'previous' ? 'resp_prior' : 'resp_found';
        const body = {input:'Q', previous_response_id:'resp_prior', background:true};
        const snap = {object:'response', id:rid, previous_response_id:'resp_prior', status,
          store:true, background:true, output:[], metadata:{}};
        const items = [];
        if (scenario === 'valid_turn' || scenario === 'foreign_turn') {
          body.reasoning = {context:'current_turn'};
          snap.reasoning = body.reasoning;
          snap.input_transformations = [{id:'rs_old',type:'reasoning',action:'removed',reason:'turn_boundary'}];
          if (scenario === 'valid_turn') items.push({type:'reasoning',id:'rs_old',
            summary:[{type:'summary_text',text:'prior'}]});
        }
        if (conflict === 'approval') {
          const decision = {type:'mcp_approval_response', approval_request_id:'ask', approve:true};
          items.push({...decision, id:'old', approve:false});
          body.input = [decision];
        }
        const inherited = {previous_response_id:conflict === 'history' ? 'wrong' : 'resp_prior', items};
        const options = {...(byKey ? lookup : {responseId:rid}), toolHistory:{inherited}};
        let calls = 0;
        const client = {responses:{[byKey ? 'create' : 'retrieve']:async () => {
          calls++;
          Object.assign(inherited,{previous_response_id:conflict ? 'resp_prior' : 'changed', items:[]});
          return snap;
        }}};
        const read = byKey ? recoverStoredResponse : retrieveStoredResponse;
        await assert.rejects(read(client, body, options), e =>
          e instanceof (conflict ? ResponseStreamProtocolError : ResponsePending) &&
          (byKey && conflict ? e.response_id == null : e.response_id === rid));
        // A first lookup by key cannot compare an unknown response ID.
        const local = ['history', 'approval'].includes(conflict) || (conflict === 'previous' && !byKey);
        assert.equal(calls, local ? 0 : 1);
      }
    }
  }
});

test('pending work binds published approvals without closing open items', async () => {
  const decision = {type:'mcp_approval_response', approval_request_id:'ask', approve:true};
  const proposal = {type:'mcp_approval_request', id:'ask', name:'read', server_label:'project', arguments:'{}'};
  const body = {input:[decision], previous_response_id:'resp_prior', background:true};
  const call = {...proposal, type:'mcp_call', id:'call', approval_request_id:'ask', status:'calling',
    output:null, error:null};
  const snap = {object:'response', id:'resp_found', previous_response_id:'resp_prior',
    status:'in_progress', store:true, background:true, metadata:{}};
  for (const [item, valid] of [[call, true], [{...call, name:'other'}, false],
    [{...call, status:'in_progress', arguments:'{'}, true],
    [{...call, status:'in_progress', arguments:'['}, false],
    [{type:'code_interpreter_call', id:'ci', status:'interpreting'}, true]]) {
    let sent = 0;
    const client = {responses:{create:async () => { sent++; return {...snap, output:[item]}; }}};
    await assert.rejects(recoverStoredResponse(client, body, {...lookup, mcpApprovalRequests:[proposal]}),
      e => valid ? e instanceof ResponsePending && e.response_id === 'resp_found' :
        e instanceof ResponseStreamProtocolError && e.response_id == null);
    assert.equal(sent, 1);
  }
});

test('open searches check execution and reserve visible client IDs', async () => {
  const prior = {type:'function_call_output', id:'out', call_id:'prior', output:'answer'};
  for (const execution of ['server', 'client']) {
    const tools = [{type:'tool_search', execution}];
    const request = {input:[prior], tools, background:true};
    const start = {type:'tool_search_call', id:'ts', execution, status:'in_progress',
      call_id:execution === 'client' ? 'fresh' : null, arguments:{}};
    for (const change of [null, {call_id:'prior'}, {arguments:{paths:['x']}}]) {
      let sent = 0;
      const client = {responses:{retrieve:async () => {
        sent++;
        return {id:'resp_live', object:'response', status:'in_progress', metadata:{},
          tools, background:true, store:true, output:[{...start, ...change}]};
      }}};
      await assert.rejects(retrieveStoredResponse(client, request, {responseId:'resp_live'}),
        e => e instanceof (change ? ResponseStreamProtocolError : ResponsePending) && e.response_id === 'resp_live');
      assert.equal(sent, 1);
    }
  }
});

test('invalid JSON lookups cannot supply a new ID', async () => {
  const body = {input:'Q', previous_response_id:'resp_prior'};
  const reply = {object:'response', id:'resp_found', previous_response_id:'wrong', status:'completed',
    output:[], store:true, background:false, metadata:{}};
  for (const responseId of [undefined, 'resp_found']) {
    const client = {responses:{create:async () => reply}};
    await assert.rejects(recoverStoredResponse(client, body, {...lookup,responseId}),
      e => e instanceof ResponseStreamProtocolError && /context differs/.test(e.message) && e.response_id === responseId);
  }
});

test('a self-parent is neither a polling ID nor a completed answer', async () => {
  const body = {input:'Q', previous_response_id:'resp_prev', background:true};
  for (const status of ['queued','in_progress','completed']) {
    const reply = {object:'response', id:'resp_prev', previous_response_id:'resp_prev', status,
      output:[], store:true, background:true, metadata:{}};
    const client = {responses:{create:async () => reply}};
    await assert.rejects(recoverStoredResponse(client, body, lookup),
      e => e instanceof ResponseStreamProtocolError && /reuses its previous/.test(e.message) && e.response_id == null);
  }
});

test('recovery checks tool defaults before returning a pending ID', async () => {
  const base = {id:'resp_pending',object:'response',status:'queued',store:true,background:true,
    metadata:{},output:[],created_at:1,tools:[],tool_choice:'auto',parallel_tool_calls:true,max_tool_calls:null};
  for (const original of [{},{max_tool_calls:null,parallel_tool_calls:null}]) {
    const request = {input:'Q',background:true,...original};
    for (const change of [{},{tool_choice:'none'},{max_tool_calls:1},{parallel_tool_calls:false}]) {
      let count = 0;
      const client = {responses:{create:async () => {
        count++;
        return {...base,...change};
      }}};
      await assert.rejects(recoverStoredResponse(client,request,lookup),error =>
        Object.keys(change).length ? error instanceof ResponseStreamProtocolError && error.response_id == null :
          error instanceof ResponsePending && error.response_id === base.id);
      assert.equal(count,1);
    }
  }
});

test('resume after a tool default conflict keeps the last confirmed position', async () => {
  const body = { input: 'Q', stream: true };
  const base = { id: 'resp_a', object: 'response', status: 'in_progress', background: false,
    store: true, metadata: {}, output: [] };
  const cursor = new ResponseStreamCursor(base.id);
  const opening = { type: 'response.created', sequence_number: 0, response: base };
  const end = { type: 'response.completed', sequence_number: 1,
    response: { ...base, status: 'completed', tool_choice: 'auto' } };
  const bad = { ...end, response: { ...end.response, tool_choice: 'none' } };
  const reads = [];
  const client = { responses: { retrieve: async (id, query) => {
    assert.equal(id, base.id);
    reads.push(query.starting_after);
    return reads.length === 1 ? [opening, bad] : [end];
  } } };
  await assert.rejects(resumeStoredResponse(client, body, { cursor }), /tool choice/);
  assert.equal(cursor.sequence_number, 0);
  assert.equal(cursor.terminal, false);
  assert.equal(await resumeStoredResponse(client, body, { cursor }), end.response);
  assert.equal(cursor.terminal, true);
  assert.deepEqual(reads, [undefined, 0]);
});

test('full replay binds the observed diagnostic', async () => {
  const request = { input: 'Q', stream: true };
  const base = { id: 'resp_a', object: 'response', status: 'in_progress', store: true,
    background: false, metadata: {}, output: [] };
  const created = { type: 'response.created', sequence_number: 0, response: base };
  const failure = { code: 'server_error', message: 'Execution stopped', type: 'provider_error' };
  for (const [status, key, diagnostic, changed] of [
    ['failed', 'error', failure, { ...failure, code: 'invalid_prompt' }],
    ['failed', 'error', failure, { ...failure, type: 'other' }],
    ['failed', 'error', failure, { ...failure, message: 'Other' }],
    ['incomplete', 'incomplete_details', { reason: 'max_output_tokens' }, { reason: 'content_filter' }],
    ['incomplete', 'incomplete_details', {}, { reason: null }],
  ]) {
    const frames = info => [created, { type: 'response.' + status, sequence_number: 1,
      response: { ...base, status, [key]: info } }];
    const cursor = new ResponseStreamCursor(base.id);
    const observed = await readResponseTerminal(frames(diagnostic), { cursor, request });
    const saved = structuredClone(observed);
    const reads = [];
    const client = { responses: { retrieve: async (id, query) => {
      reads.push([id, query]);
      return frames(reads.length === 1 ? changed : diagnostic);
    } } };
    const replay = () => replayStoredResponse(client, request, { cursor, observed });
    await assert.rejects(replay(), /Replay differs/);
    assert.deepEqual(reads, [[base.id, { stream: true }]]);
    assert.deepEqual(await replay(), saved);
    assert.deepEqual(observed, saved);
    assert.deepEqual([cursor.sequence_number, cursor.terminal], [1, true]);
  }
});

test('full replay compares accounting and resolved settings', async () => {
  const request = { input: 'Q', stream: true };
  const base = { id: 'resp_a', object: 'response', status: 'in_progress', store: true,
    background: false, metadata: {}, output: [], created_at: 20, tools: [],
    tool_choice: 'auto', parallel_tool_calls: true, max_tool_calls: null };
  const usage = { input_tokens: 10, output_tokens: 2, total_tokens: 12,
    input_tokens_details: { cached_tokens: 1, cache_write_tokens: 2 },
    output_tokens_details: { reasoning_tokens: 1 } };
  const end = { ...base, status: 'completed', usage, completed_at: 21,
    temperature: 0, prompt_cache_retention: 'in_memory',
    prompt_cache_options: { mode: 'implicit', ttl: '30m' } };
  const frames = response => [
    { type: 'response.created', sequence_number: 0, response: base },
    { type: 'response.completed', sequence_number: 1, response },
  ];
  const cursor = new ResponseStreamCursor(base.id);
  const observed = await readResponseTerminal(frames(end), { cursor, request });
  const saved = structuredClone(observed);
  const replay = change => replayStoredResponse({
    responses: { retrieve: async () => frames({ ...end, ...change }) },
  }, request, { cursor, observed });
  for (const change of [
    { usage: { ...usage, input_tokens: 9, output_tokens: 3 } },
    { usage: { ...usage, input_tokens_details: { cached_tokens: 2, cache_write_tokens: 1 } } },
    { completed_at: 21.5 }, { temperature: 0.1 }, { instructions: 'Other' },
    { access_programs: ['other'] },
  ]) {
    await assert.rejects(replay(change), /Replay differs/);
  }
  await assert.rejects(replay({prompt_cache_retention:'24h'}), /cache retention differs/);
  await assert.rejects(replay({prompt_cache_options:null}), /cache settings/);
  const reply = await replay({ completed_at: 21.0, temperature: -0, prompt_cache_retention: 'in-memory' });
  assert.deepEqual(reply.usage, usage);
  assert.deepEqual(observed, saved);
  assert.deepEqual([cursor.sequence_number, cursor.terminal], [1, true]);
});

test('saved operation must match before full replay', async () => {
  const base = { id: 'resp_a', object: 'response', status: 'in_progress', background: false,
    store: true, metadata: {}, output: [] };
  const end = { ...base, status: 'completed' };
  const full = [{ type: 'response.created', sequence_number: 0, response: base },
    { type: 'response.completed', sequence_number: 1, response: end }];
  for (const flags of [{}, { store: null, background: null, metadata: null },
    { store: true, background: false, metadata: {} }]) {
    const request = { input: 'Q', stream: true, ...flags };
    const cursor = new ResponseStreamCursor(base.id);
    const observed = await readResponseTerminal(full, { cursor, request });
    const reads = [];
    const client = { responses: { retrieve: async (id, query) => {
      reads.push([id, query]);
      return full;
    } } };
    const replay = saved => replayStoredResponse(client, request, { cursor, observed: saved });
    for (const [key, wrong] of [['background', true], ['store', false], ['metadata', { job: 'other' }]]) {
      const missing = { ...observed };
      delete missing[key];
      for (const saved of [missing, { ...observed, [key]: null }, { ...observed, [key]: wrong },
        { ...observed, [key]: Number(observed[key] === true) }]) {
        await assert.rejects(replay(saved), /original operation/);
        assert.deepEqual(reads, []);
      }
    }
    await assert.rejects(replay({...observed,multi_agent:{enabled:true}}), /multi-agent/);
    assert.deepEqual(reads, []);
    assert.deepEqual(await replay(structuredClone(observed)), end);
    assert.deepEqual(reads, [[base.id, { stream: true }]]);
    assert.deepEqual([cursor.sequence_number, cursor.terminal], [1, true]);
  }
});

test('full replay uses one GET and preserves the verified cursor', async () => {
  const body = { input: 'Q', stream: true };
  const base = { id: 'resp_a', object: 'response', status: 'in_progress', background: false,
    store: true, metadata: {}, output: [] };
  const created = { type: 'response.created', sequence_number: 0, response: base };
  const progress = { type: 'response.in_progress', sequence_number: 1, response: base };
  const end = { type: 'response.completed', sequence_number: 2, response: { ...base, status: 'completed' } };
  const full = [created, progress, end];
  const live = new ResponseStreamCursor(base.id);
  const observed = await readResponseTerminal(full, { cursor: live, request: body });
  const token = live.checkpoint(auth);
  const cursor = ResponseStreamCursor.fromCheckpoint(token, { ...auth, responseId: base.id });
  let reads = [];
  function replay(events, params = {}, request = body) {
    reads = [];
    const client = { responses: { retrieve: async (id, query) => {
      reads.push([id, query]);
      return events;
    } } };
    return replayStoredResponse(client, request, { cursor, observed, ...params });
  }
  for (const params of [{ observed: null }, { observed: { ...observed, id: 'resp_other' } },
    { cursor: null }, { responseId: base.id }]) {
    await assert.rejects(replay(full, params), ResponseStreamProtocolError);
    assert.deepEqual(reads, []);
  }
  await assert.rejects(replay(full, {}, { ...body, input: 'changed' }), /changed/);
  assert.deepEqual(reads, []);
  for (const events of [[end], [{ ...end, sequence_number: 0 }], [created, end], full.slice(0, -1),
    [created, { ...end, sequence_number: 1 }], [...full, progress],
    [created, progress, { ...end, response: { ...observed, id: 'resp_other' } }]]) {
    await assert.rejects(replay(events), ResponseStreamProtocolError);
    assert.deepEqual(reads, [[base.id, { stream: true }]]);
    assert.equal(cursor.checkpoint(auth), token);
  }
  for (const params of [{ observed: { ...observed, output: [{ id: 'changed' }] } },
    { cursor: new ResponseStreamCursor(base.id, 2), observed: null },
    { cursor: new ResponseStreamCursor(base.id, 0, true), observed: null }]) {
    await assert.rejects(replay(full, params), ResponseStreamProtocolError);
  }
  assert.equal(await replay(full), observed);
  assert.deepEqual(reads, [[base.id, { stream: true }]]);
  assert.equal(cursor.checkpoint(auth), token);
});

test('replay keeps live prompt defaults and phase', async () => {
  const body = { prompt: { id: 'pmpt_a' }, stream: true };
  const base = { id: 'resp_a', object: 'response', status: 'in_progress', background: false,
    store: true, metadata: {}, output: [], prompt: { ...body.prompt, version: '1' }, parallel_tool_calls: false };
  const cursor = new ResponseStreamCursor(base.id);
  const start = { type: 'response.created', sequence_number: 0, response: base };
  await assert.rejects(readResponseTerminal([start], { request: body, cursor }), /before a terminal/);
  for (const changes of [{ status: 'queued' }, { prompt: { ...body.prompt, version: '2' } },
    { parallel_tool_calls: true }, {}]) {
    const resource = { ...base, ...changes }, reply = { ...resource, status: 'completed' };
    const end = { type: 'response.completed', sequence_number: 1, response: reply };
    const client = { responses: { retrieve: async () => [{ ...start, response: resource }, end] } };
    const attempt = replayStoredResponse(client, body, { cursor });
    if (Object.keys(changes).length) await assert.rejects(attempt, ResponseStreamProtocolError);
    else assert.equal(await attempt, reply);
    assert.deepEqual([cursor.sequence_number, cursor.terminal, cursor.prompt_version], [0, false, '1']);
  }
});

test('prompt tool defaults cannot change across a live cursor', async () => {
  const body = { prompt: { id: 'pmpt_a', version: '1' }, stream: true };
  const base = { id: 'resp_a', object: 'response', status: 'in_progress', background: false,
    store: true, metadata: {}, output: [], prompt: body.prompt, tool_choice: 'none',
    parallel_tool_calls: false, max_tool_calls: 2 };
  const cursor = new ResponseStreamCursor(base.id);
  let event = { type: 'response.created', sequence_number: 0, response: base };
  const client = { responses: { retrieve: async () => [event] } };
  await assert.rejects(resumeStoredResponse(client, body, { cursor }), /before a terminal/);
  for (const change of [{ tool_choice: 'auto' }, { parallel_tool_calls: true }, { max_tool_calls: null }, {}]) {
    const response = { ...base, status: 'completed', ...change };
    event = { type: 'response.completed', sequence_number: 1, response };
    if (Object.keys(change).length) {
      await assert.rejects(resumeStoredResponse(client, body, { cursor }), /Prompt tool setting changed/);
      assert.equal(cursor.sequence_number, 0);
    } else {
      assert.equal(await resumeStoredResponse(client, body, { cursor }), response);
    }
  }
  assert.equal(cursor.terminal, true);
});

test('tool defaults allow inherited prompt settings and sparse notifications', async () => {
  const base = {id:'resp_a',object:'response',status:'in_progress',store:true,background:false,
    metadata:{},output:[]};
  const prompt = {id:'pmpt_test',version:'2'};
  async function check(request,snapshot,acceptable) {
    const client = {responses:{retrieve:async ()=>snapshot}};
    await assert.rejects(retrieveStoredResponse(client,request,{responseId:base.id}),
      acceptable ? ResponsePending : ResponseStreamProtocolError);
  }
  await check({input:'Q'},base,true);
  await check({input:'Q'},{...base,parallel_tool_calls:false},false);
  const inherited = {...base,created_at:1,prompt,tool_choice:'none',parallel_tool_calls:false,max_tool_calls:2};
  await check({prompt},inherited,true);
  await check({prompt,parallel_tool_calls:null},inherited,false);
  await check({prompt,max_tool_calls:null},inherited,false);
  const full = {...base,created_at:1,tools:[],tool_choice:'auto',parallel_tool_calls:true,max_tool_calls:null};
  for (const field of ['tool_choice','parallel_tool_calls','max_tool_calls']) {
    const missing = {...full};
    delete missing[field];
    await check({input:'Q'},missing,false);
  }
  await assert.rejects(retrieveStoredResponse(null,{input:'Q',tool_choice:null},{responseId:base.id}),
    ResponseStreamProtocolError);
});

test('lookup checks inference settings before returning a pending ID', async () => {
  const request = {input: 'Q', background: true, truncation: 'auto', reasoning: {effort: 'high'}};
  for (const change of [{reasoning: {effort: 'low'}}, {truncation: 'disabled'}]) {
    let calls = 0;
    const client = {responses: {create: async () => {
      calls++;
      return {...request, id: 'resp_pending', object: 'response', status: 'queued',
        store: true, output: [], metadata: {}, ...change};
    }}};
    await assert.rejects(recoverStoredResponse(client, request, lookup), ResponseStreamProtocolError);
    assert.equal(calls, 1);
  }
  for (const change of [{reasoning: []}, {reasoning: {mode: null}},
    {reasoning: {summary: 'auto', generate_summary: 'concise'}},
    {reasoning: {effort: 'wrong'}}, {truncation: true}]) {
    await assert.rejects(recoverStoredResponse(null, {...request, ...change}, lookup), ResponseStreamProtocolError);
  }
});

test('only the original operation can yield a pending ID', async () => {
  const request = { input: 'Q', background: true, metadata: { run: '02', key: '会话' },
    user: 'subject', safety_identifier: 'client', personality: 'friendly',
    prompt_cache_key:'', prompt_cache_retention:'in-memory',
    prompt_cache_options:{mode:'explicit',ttl:'12h'},
    instructions: 'Read only', max_output_tokens: 32, temperature: 0, top_p: 0.7 };
  const pending = { ...request, id: 'resp_pending', object: 'response', status: 'queued', store: true,
    output: [], metadata: { key: '会话', run: '02' } };
  for (const fields of [{}, { background: 1 }, { background: false }, { metadata: null },
    { user: 'other' }, { safety_identifier: 'other' }, { personality: 'pragmatic' },
    { prompt_cache_key:null }, { prompt_cache_retention:'24h' },
    { prompt_cache_options:{mode:'implicit',ttl:'12h'} },
    { metadata: { key: '会话', run: '01' } }, { metadata: [] }, { instructions: 'Changed' },
    { temperature: false }, { top_p: 0.5 }, { max_output_tokens: 31 }]) {
    let attempts = 0;
    const client = { responses: { create: async (body, options) => {
      assert.equal(++attempts, 1);
      assert.equal(options.maxRetries, 0);
    assert.equal(options.fetchOptions.redirect, 'error');
      assert.deepEqual(body, { ...request, q4t_replay_only: true });
      return { ...pending, ...fields };
    } } };
    await assert.rejects(recoverStoredResponse(client, request, lookup), error =>
      Object.keys(fields).length ? error instanceof ResponseStreamProtocolError && error.response_id == null
        : error instanceof ResponsePending && error.response_id === pending.id);
    assert.equal(attempts, 1);
  }
  for (const change of [{user:1},{safety_identifier:[]},{personality:null}]) {
    const client = {responses:{create:() => assert.fail('sent an invalid request')}};
    await assert.rejects(recoverStoredResponse(client,{...request,...change},lookup),/original Response field/);
  }
  for (const change of [{prompt_cache_key:1},{prompt_cache_key:'𐀀'.repeat(513)},
    {prompt_cache_retention:'30m'},{prompt_cache_options:null},{prompt_cache_options:{prewarm:1}}]) {
    const client = {responses:{create:() => assert.fail('sent an invalid request')}};
    await assert.rejects(recoverStoredResponse(client,{...request,...change},lookup),/cache/);
  }
});

test('lookup diagnostics retain only IDs confirmed before a malformed event', async () => {
  const request = {input:'Q',stream:true};
  const base = {id:'resp_ok',object:'response',status:'in_progress',store:true,metadata:{},output:[],background:false};
  for (const responseId of [undefined, 'resp_ok']) {
    for (const [change,number] of [[{},0],[{id:'msg_wrong'},0],[{object:'message'},0],[{},1]]) {
      async function* events() {
        yield {type:'response.created',sequence_number:number,response:{...base,...change}};
        throw new ResponseStreamProtocolError('bad next event');
      }
      const expected = Object.keys(change).length || number ? responseId : 'resp_ok';
      await assert.rejects(recoverStoredResponse({responses:{create:events}},request,{...lookup,responseId}),
        e => e instanceof ResponseStreamProtocolError && e.response_id === expected);
    }
  }
});

test('a late lookup error retains the event but cannot publish an unconfirmed terminal ID', async () => {
  const request = {input:'Q',stream:true};
  const response = {id:'resp_x',object:'response',status:'failed',error:null,
    store:true,metadata:{},output:[],background:false};
  const diagnostic = {type:'error',sequence_number:1,code:'object_commit_unknown',message:'check'};
  async function* events() {
    yield {type:'response.failed',sequence_number:0,response};
    yield diagnostic;
  }
  for (const responseId of [undefined, 'resp_x']) {
    await assert.rejects(recoverStoredResponse({responses:{create:events}},request,{...lookup,responseId}),
      e => e instanceof ResponseStreamError && e.response_id === responseId && e.event === diagnostic);
  }
});

test('a foreign receipt closes the stream before any later tool output', async () => {
  let closed = false;
  async function* events() {
    try {
      yield { type: 'response.created', sequence_number: 0, response: {
        id: 'resp_other', background: false, store: true, metadata: { run: 'other' } } };
      assert.fail('Continued after foreign snapshot');
    } finally {
      closed = true;
    }
  }
  await assert.rejects(recoverStoredResponse({ responses: { create: events } },
    { stream: true, metadata: { run: 'original' } }, lookup), /original operation/);
  assert.equal(closed, true);
});

test('unavailable or invalid receipt lookup never contacts the SDK', async () => {
  const caps = { responses: { creation_receipt: receipt } };
  const cases = [[{}, 'key', {}], [{}, 'key', { responses: {} }]];
  for (const field of Object.keys(receipt)) {
    cases.push([{}, 'key', { responses: { creation_receipt: { ...receipt, [field]: null } } }]);
  }
  for (const key of ['', 1, 'a,b', 'a b', 'k\n', 'x'.repeat(256), '键']) cases.push([{}, key, caps]);
  for (const bad of [null, [], {store: false}, {store: 1}, {stream: 0}, {q4t_replay_only: false},
    {extra_headers: {}}, {extra_body: {}}, {extra_query: {}}]) cases.push([bad, 'key', caps]);
  for (const [request, key, capabilities] of cases) {
    await assert.rejects(recoverStoredResponse(null, request, {key, capabilities}), ResponseStreamProtocolError);
  }
});

function failedFixture() {
  return { id: 'r', object: 'response', status: 'failed', output: [], usage: null,
    error: { code: 'server_error', type: 'background_execution_interrupted', message: 'Execution owner ended' },
    completed_at: null, incomplete_details: null };
}

test('terminal diagnostics keep public causes and projections', async () => {
  for (const [code, type] of [['server_error', 'background_execution_interrupted'],
    ['server_error', 'original'], ['invalid_prompt', 'context_length_exceeded'],
    ['rate_limit_exceeded', 'client_tpm_exhausted'], ['image_file_not_found']]) {
    const error = { code, message: 'detail', ...(type && { type }) };
    const resource = { ...failedFixture(), error };
    assert.equal(readResponseResource(resource), resource);
    assert.deepEqual(responseClientCalls(resource), []);
  }
  const response = { id: 'r', status: 'failed', error: { code: 'server_error' } };
  assert.equal(await readResponseTerminal([{ type: 'response.failed', response }]), response);
  for (const incomplete_details of [{}, { reason: 'max_output_tokens' }, { reason: 'content_filter' }]) {
    const resource = { id: 'r', object: 'response', status: 'incomplete', output: [], error: null, incomplete_details };
    assert.equal(readResponseResource(resource), resource);
  }
});

test('terminal diagnostics reject contradictions before dispatch', () => {
  const source = failedFixture();
  const missing = failedFixture();
  delete missing.error;
  const bad = [{ error: null }, { error: [] }, { error: {} }, { status: 'cancelled' },
    { completed_at: 1 }, { incomplete_details: {} }, { status: 'incomplete' },
    { status: 'cancelled', error: null, incomplete_details: {} }];
  for (const patch of [{ code: 'background_execution_interrupted' }, { code: [] }, { type: 3 },
    { type: '' }, { message: false }, { message: null }]) bad.push({ error: { ...source.error, ...patch } });
  const stripped = { id: 'r', object: 'response', status: 'failed', output: [], store: true, created_at: 1 };
  for (const resource of [missing, stripped, { ...source, error: { code: 'server_error' } },
    ...bad.map(patch => ({ ...source, ...patch }))]) {
    assert.throws(() => responseClientCalls(resource),
      err => err instanceof ResponseStreamProtocolError && err.response_id === 'r');
  }
  for (const incomplete_details of [null, [], 'reason', { reason: 'length' }, { reason: false }]) {
    assert.throws(() => readResponseResource({ id: 'r', object: 'response', status: 'incomplete',
      output: [], error: null, incomplete_details }), ResponseStreamProtocolError);
  }
});

test('terminal diagnostics preserve cursor and unknown event', async () => {
  const cursor = new ResponseStreamCursor('r', 2);
  const calls = [];
  const opts = { cursor, retrieveStored: async id => { calls.push(id); return { ...failedFixture(), error: null }; } };
  const event = { type: 'response.failed', sequence_number: 3, response: { ...failedFixture(), error: null } };
  await assert.rejects(readResponseTerminal([event], opts), ResponseStreamProtocolError);
  assert.deepEqual([cursor.sequence_number, calls], [2, []]);
  await assert.rejects(readResponseTerminal([], opts), ResponseStreamProtocolError);
  assert.deepEqual([cursor.sequence_number, calls], [2, ['r']]);
  const unknown = { type: 'error', code: 'object_commit_unknown', message: 'Read r', sequence_number: 3 };
  await assert.rejects(readResponseTerminal([unknown], opts),
    err => err instanceof ResponseStreamError && err.event === unknown && err.response_id === 'r');
  assert.deepEqual([cursor.sequence_number, calls], [2, ['r']]);
  const response = failedFixture();
  assert.equal(await readResponseTerminal([{ ...event, response }], opts), response);
  assert.equal(cursor.sequence_number, 3);
});

function usageFixture() {
  return {
    object: 'response', id: 'r', status: 'completed', created_at: 1,
    output: [], prompt_cache_options: {}, usage: {
      input_tokens: 8, output_tokens: 2, total_tokens: 10,
      input_tokens_details: { cached_tokens: 5, cache_write_tokens: 3 },
      output_tokens_details: { reasoning_tokens: 2 },
    },
  };
}

test('hosted usage checks separate search, image and cache counts', () => {
  const image = { input_tokens: 7, input_tokens_details: { text_tokens: 5, image_tokens: 2 },
    output_tokens: 3, total_tokens: 10 };
  const split = { cached_text_tokens: 2, cached_image_tokens: 1 };
  const report = { image_gen: image, web_search: { num_requests: 0 } };
  for (const extra of [{}, { cached_tokens: 3 }, { cached_tokens_details: split },
    { cached_tokens: 3, cached_tokens_details: split, output_tokens_details: { text_tokens: 0, image_tokens: 3 } }]) {
    const reply = { ...usageFixture(), tool_usage: { ...report, image_gen: { ...image, ...extra } } };
    assert.equal(readResponseResource(reply), reply);
  }
  const invalid = [null, [], {}, { ...report, extra: 1 }, { ...report, web_search: {} },
    { ...report, web_search: { num_requests: 1, other: 0 } }];
  for (const num_requests of [true, -1, 0.5, '1', 2 ** 53, NaN])
    invalid.push({ ...report, web_search: { num_requests } });
  for (const change of [{ total_tokens: 9 }, { extra: 1 }, { input_tokens_details: null },
    { input_tokens_details: { text_tokens: 8, image_tokens: -1 } },
    { input_tokens_details: { text_tokens: 4, image_tokens: 2 } },
    { cached_tokens: 8 }, { cached_tokens: null },
    { cached_tokens_details: { cached_text_tokens: 0, cached_image_tokens: 3 } },
    { cached_tokens: 4, cached_tokens_details: split },
    { output_tokens_details: { text_tokens: 2, image_tokens: 0 } },
    { output_tokens_details: { image_tokens: 3 } }])
    invalid.push({ ...report, image_gen: { ...image, ...change } });
  for (const tool_usage of invalid)
    assert.throws(() => readResponseResource({ ...usageFixture(), tool_usage }),
      error => error instanceof ResponseStreamProtocolError && error.response_id === 'r');
  assert.throws(() => readResponseResource(usageFixture(), {
    request: { input: 'Q', tool_usage: report },
  }), /Output field/);
});

test('hosted usage and model usage are checked before polling', async () => {
  const pending = { object: 'response', id: 'resp_found', background: true, store: true,
    output: [], metadata: {} };
  const { usage } = usageFixture();
  for (const status of ['queued', 'in_progress']) {
    for (const change of [{}, { usage }, { usage: { ...usage, total_tokens: 1 } },
      { tool_usage: {} }, { tool_usage: null }]) {
      const client = { responses: { retrieve: () => ({ ...pending, status, ...change }) } };
      const error = !Object.keys(change).length || change.usage === usage ? ResponsePending : ResponseStreamProtocolError;
      await assert.rejects(retrieveStoredResponse(client, { input: 'Q', background: true },
        { responseId: pending.id }), e => e instanceof error && e.response_id === pending.id);
    }
  }
});

test('hosted usage cannot bind an invalid first terminal ID', async () => {
  const valid = { type: 'response.completed', sequence_number: 0, response: usageFixture() };
  for (const change of [{ tool_usage: null }, { usage: { ...valid.response.usage, total_tokens: 1 } }]) {
    const bad = { ...valid, response: { ...valid.response, id: 'resp_wrong', ...change } };
    async function* cut() {
      yield bad;
      assert.fail('requested another frame after invalid usage');
    }
    for (const stream of [[bad], cut()]) {
      const cursor = new ResponseStreamCursor();
      await assert.rejects(readResponseTerminal(stream, { cursor }),
        error => error instanceof ResponseStreamProtocolError && /usage/.test(error.message));
      assert.deepEqual([cursor.response_id, cursor.sequence_number, cursor.terminal], [null, null, false]);
      assert.equal(await readResponseTerminal([valid], { cursor }), valid.response);
      assert.deepEqual([cursor.response_id, cursor.sequence_number, cursor.terminal], ['r', 0, true]);
    }
  }
});

test('hosted usage must survive full replay unchanged', async () => {
  const request = { input: 'Q', stream: true };
  const base = { object: 'response', id: 'resp_a', status: 'in_progress', store: true,
    background: false, metadata: {}, output: [], created_at: 1, tools: [],
    tool_choice: "auto", parallel_tool_calls: true, max_tool_calls: null };
  const image = { input_tokens: 0, input_tokens_details: { image_tokens: 0, text_tokens: 0 },
    output_tokens: 0, total_tokens: 0 };
  const report = { web_search: { num_requests: 0 }, image_gen: image };
  const end = { ...base, status: 'completed', usage: usageFixture().usage };
  const billed = { ...end, tool_usage: report };
  const frames = response => [
    { type: 'response.created', sequence_number: 0, response: base },
    { type: 'response.completed', sequence_number: 1, response },
  ];
  for (const [original, change] of [[billed, end], [end, billed],
    [billed, { ...end, tool_usage: { ...report, web_search: { num_requests: 1 } } }]]) {
    const cursor = new ResponseStreamCursor(base.id);
    const observed = await readResponseTerminal(frames(original), { cursor, request });
    const replay = reply => replayStoredResponse({
      responses: { retrieve: async () => frames(reply) },
    }, request, { cursor, observed });
    await assert.rejects(replay(change), /Replay differs/);
    assert.deepEqual([cursor.sequence_number, cursor.terminal], [1, true]);
    assert.deepEqual(await replay(original), original);
  }
});

test('usage is required on completed and incomplete resources, including stored lookups', () => {
  for (const status of ['completed', 'incomplete']) {
    const response = { ...usageFixture(), status };
    assert.equal(readResponseResource(response), response);
    for (const key of Object.keys(response.usage)) {
      const usage = { ...response.usage };
      delete usage[key];
      assert.throws(() => readResponseResource({ ...response, usage }), ResponseStreamProtocolError);
    }
    for (const usage of [null, [], { ...response.usage, total_tokens: 11 }]) {
      assert.throws(() => readResponseResource({ ...response, usage }), ResponseStreamProtocolError);
    }
    delete response.usage;
    assert.throws(() => readResponseResource(response), ResponseStreamProtocolError);
  }
  const legacy = usageFixture();
  delete legacy.prompt_cache_options;
  delete legacy.usage.input_tokens_details.cache_write_tokens;
  assert.equal(readResponseResource(legacy), legacy);
  legacy.prompt_cache_retention = 'in-memory';
  assert.throws(() => readResponseResource(legacy), ResponseStreamProtocolError);
});

test('usage counts remain bounded even with a matching total', () => {
  const response = usageFixture();
  const invalid = [
    { input_tokens_details: { cached_tokens: 6, cache_write_tokens: 3 } },
    { input_tokens_details: { cached_tokens: 1, cache_write_tokens: null } },
    { input_tokens_details: { cached_tokens: false, cache_write_tokens: 0 } },
    { output_tokens_details: { reasoning_tokens: 3 } },
    { output_tokens_details: { reasoning_tokens: 0.5 } },
    ...[true, -1, 2 ** 53 - 8, '2'].map(n => ({
      output_tokens: n, total_tokens: 8 + Number(n), output_tokens_details: { reasoning_tokens: 0 },
    })),
  ];
  for (const patch of invalid) {
    const usage = { ...response.usage, ...patch };
    assert.throws(() => readResponseResource({ ...response, usage }), ResponseStreamProtocolError);
  }
});

test('active, failed and cancelled resources may have unknown usage', async () => {
  const response = usageFixture();
  for (const status of ['failed', 'cancelled']) {
    const resource = { ...response, status, usage: null };
    assert.equal(readResponseResource(resource), resource);
    resource.usage = { ...response.usage, total_tokens: 0 };
    assert.throws(() => readResponseResource(resource), ResponseStreamProtocolError);
  }
  const active = { ...response, status: 'in_progress', usage: null };
  const events = [{ type: 'response.created', response: active, sequence_number: 0 },
    { type: 'response.completed', response, sequence_number: 1 }];
  assert.equal(await readResponseTerminal(events), response);
  active.usage = { ...response.usage, total_tokens: 11 };
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(events, { cursor }), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, null);
});

test('invalid terminal usage leaves the cursor replayable without an implicit retry', async () => {
  const response = usageFixture();
  const invalid = { ...response, usage: { ...response.usage, total_tokens: 0 } };
  const cursor = new ResponseStreamCursor('r', 4);
  const calls = [];
  const retrieveStored = async id => { calls.push(id); return invalid; };
  const event = { type: 'response.completed', sequence_number: 5, response };
  for (const events of [[{ ...event, response: invalid }], []]) {
    await assert.rejects(readResponseTerminal(events, { cursor, retrieveStored }),
      err => err instanceof ResponseStreamProtocolError && err.response_id === 'r');
    assert.equal(cursor.sequence_number, 4);
  }
  assert.deepEqual(calls, ['r']);
  assert.equal(await readResponseTerminal([event], { cursor }), response);
  assert.equal(cursor.sequence_number, 5);
});

function messageFixture() {
  const message = { type: 'message', id: 'msg_a', role: 'assistant' };
  const content = [{ type: 'output_text', text: '答案🌱' }, { type: 'refusal', refusal: '拒绝' }];
  const item = { ...message, content };
  const response = { object: 'response', id: 'resp_a', status: 'completed', output: [{ type: 'reasoning' }, item] };
  const events = [
    { type: 'response.created', response: { id: 'resp_a' } },
    { type: 'response.output_item.added', output_index: 1, item: { ...message, content: [] } },
  ];
  for (const [n, part] of content.entries()) {
    const key = n === 0 ? 'text' : 'refusal';
    const position = { output_index: 1, content_index: n, item_id: item.id };
    events.push(
      { ...position, type: 'response.content_part.added', part: { ...part, [key]: '' } },
      { ...position, type: 'response.' + part.type + '.delta', delta: part[key] },
      { ...position, type: 'response.' + part.type + '.done', [key]: part[key] },
      { ...position, type: 'response.content_part.done', part: { ...part } },
    );
  }
  events.push({ type: 'response.output_item.done', output_index: 1, item },
    { type: 'response.completed', response });
  events.forEach((event, index) => { event.sequence_number = index; });
  return { events, response, request: { stream: true } };
}

test('failure preserves partial messages and refusals', async () => {
  const { events, request, response } = messageFixture();
  const prefix = events.slice(0, 8);
  const saved = { ...response, status: 'failed' };
  const final = { type: 'response.failed', sequence_number: prefix.length, response: saved };
  for (const change of ['text', 'refusal', 'id', 'agent', 'role', 'drop', 'position']) {
    const other = structuredClone(saved);
    const message = other.output[1];
    if (change === 'text') message.content[0].text = '改写';
    else if (change === 'refusal') message.content[1].refusal = '改写';
    else if (change === 'drop') other.output = [];
    else if (change === 'position') other.output.reverse();
    else message[change] = change === 'agent' ? { agent_name: 'worker' } : 'other';
    for (const lookup of [false, true]) {
      const cursor = new ResponseStreamCursor();
      const frames = lookup ? prefix : [...prefix, { ...final, response: other }];
      await assert.rejects(readResponseTerminal(frames, { request, cursor,
        retrieveStored: () => lookup ? other : assert.fail('unexpected GET') }), ResponseStreamProtocolError);
      assert.equal(cursor.sequence_number, 0);
      assert.equal(cursor.terminal, false);
      assert.equal(await readResponseTerminal([...prefix.slice(1), final], { request, cursor }), saved);
      assert.ok(cursor.terminal);
    }
  }
  saved.output = [];
  assert.equal(readResponseResource(saved, { request }), saved);
});

test('failure preserves scores and projected citations', async () => {
  const { events, request, response } = probabilityFixture();
  events[1].item.status = 'in_progress';
  response.output[1].status = 'incomplete';
  const saved = { ...response, status: 'failed' };
  const final = { type: 'response.failed', sequence_number: 4, response: saved };
  const frames = [...events.slice(0, 4), final];
  const cancelled = { ...saved, status: 'cancelled' };
  const lookup = () => readResponseTerminal(events.slice(0, 4), { request, retrieveStored: () => cancelled });
  assert.equal(await readResponseTerminal(frames, { request }), saved);
  assert.equal(await lookup(), cancelled);
  saved.output[1].content[0].logprobs[0].logprob = -2;
  await assert.rejects(readResponseTerminal(frames, { request }), ResponseStreamProtocolError);
  await assert.rejects(lookup(), ResponseStreamProtocolError);
  const ref = { type: 'url_citation', url: 'https://q4t.invalid/a', title: '原文', start_index: 0, end_index: 1 };
  saved.output[1].content[0].annotations = [ref];
  const notice = { type: 'response.output_text.annotation.added', output_index: 1, content_index: 0,
    annotation_index: 0, item_id: 'msg_a', annotation: { ...ref }, sequence_number: 3 };
  const read = () => readResponseTerminal([notice, final], { cursor: new ResponseStreamCursor('resp_a', 2) });
  const projectedLookup = () => readResponseTerminal([notice], {
    cursor: new ResponseStreamCursor('resp_a', 2), retrieveStored: () => cancelled });
  assert.equal(await read(), saved);
  assert.equal(await projectedLookup(), cancelled);
  const item = saved.output[1];
  item.agent = { agent_name: 'root/child' };
  assert.equal(await projectedLookup(), cancelled); // Legacy notice omits the speaker.
  notice.agent = { ...item.agent };
  assert.equal(await projectedLookup(), cancelled);
  item.agent = { agent_name: 'root/other' };
  const cursor = new ResponseStreamCursor('resp_a', 2);
  await assert.rejects(readResponseTerminal([notice, final], { cursor, request: {} }), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 2);
  await assert.rejects(projectedLookup(), ResponseStreamProtocolError);
  item.agent = notice.agent;
  ref.title = '改写';
  await assert.rejects(read(), ResponseStreamProtocolError);
  await assert.rejects(projectedLookup(), ResponseStreamProtocolError);
});

test('cancelled lookup preserves the observed interval', async () => {
  const { request, response, events } = messageFixture();
  events[1].item.status = 'in_progress';
  response.status = 'cancelled';
  const message = response.output[1];
  message.status = 'incomplete';
  message.content[0].text += '，后续';
  const prefix = events.slice(0, 4);
  const retrieveStored = () => response;
  assert.equal(await readResponseTerminal(prefix, {request, retrieveStored}), response);
  for (const patch of [{status: 'failed'}, {id: 'msg_b'}, {agent: {agent_name: 'other'}},
    {role: 'user'}, {content: []}, {content: [{type: 'output_text', text: '前置答案🌱'}]}]) {
    const saved = {...response, output: [{}, {...message, ...patch}]};
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(prefix, {request, cursor, retrieveStored: () => saved}),
      ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number, 0);
  }
  message.content[0].text = events[3].delta;
  message.content[1].refusal = '替换';
  await assert.rejects(readResponseTerminal(events.slice(0, 8), {request, retrieveStored}),
    ResponseStreamProtocolError);
});

test('cancelled reasoning permits an open item and checks a resumed fragment', async () => {
  const { request, response, events } = messageFixture();
  const item = {type: 'reasoning', id: 'rs', status: 'in_progress', summary: []};
  const saved = {...response, status: 'cancelled', output: [item]};
  const retrieveStored = () => saved;
  const opened = {...events[1], output_index: 0, item: structuredClone(item)};
  assert.equal(await readResponseTerminal([events[0], opened], {request, retrieveStored}), saved);
  const delta = {type: 'response.reasoning_summary_text.delta', item_id: 'rs', summary_index: 0,
    output_index: 0, delta: '片段', sequence_number: 4};
  item.summary = [{type: 'summary_text', text: '第一片段结束'}];
  const cursor = new ResponseStreamCursor('resp_a', 3);
  assert.equal(await readResponseTerminal([delta], {cursor, request, retrieveStored}), saved);
  item.summary[0].text = '替换';
  await assert.rejects(readResponseTerminal([delta], {cursor, request, retrieveStored}), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 3);
});

test('foreground lookup binds original defaults without expanding partial options', async () => {
  const {response, events} = messageFixture();
  const saved = {...response, background:false, store:true, metadata:{}, tool_choice:'auto',
    parallel_tool_calls:true, max_tool_calls:null, tools:[]};
  for (const prompt of [false,true]) {
    const base = prompt ? {...saved, prompt:{id:'pmpt_a',version:'1'}, tool_choice:'none',
      parallel_tool_calls:false, max_tool_calls:2} : saved;
    const patches = [null, {metadata:{actor:'other'}}, {store:false}, {background:true}];
    if (!prompt) patches.push({tool_choice:'none'}, {parallel_tool_calls:false},
      {max_tool_calls:1}, {tools:[{type:'function',name:'f'}]});
    for (const patch of patches) {
      const request = {stream:true,...(prompt ? {prompt:{id:'pmpt_a'}} : {input:'Q'})};
      const observed = [];
      async function* stream() {
        Object.assign(request,patch);
        yield events[0];
      }
      const read = readResponseTerminal(stream(), {request, retrieveStored: async id => {
        observed.push(id);
        return {...base,...patch};
      }});
      if (patch) await assert.rejects(read, ResponseStreamProtocolError);
      else assert.deepEqual(await read,base);
      assert.deepEqual(observed,['resp_a']);
    }
  }
  const nulls = {input:'Q',stream:true,store:null,background:null,metadata:null,
    parallel_tool_calls:null,max_tool_calls:null};
  assert.equal(await readResponseTerminal(events.slice(0,1), {request:nulls,
    retrieveStored:async () => saved}), saved);
  await assert.rejects(readResponseTerminal(events.slice(0,1), {request:nulls,
    retrieveStored:async () => ({...saved,parallel_tool_calls:false})}), ResponseStreamProtocolError);
  const projected = {...saved,background:true,metadata:{actor:'a'},tool_choice:'none'};
  assert.equal(await readResponseTerminal(events.slice(0,1), {request:{stream:true},
    retrieveStored:async () => projected}), projected);
});

test('instructions alone bind direct calls and result handoff', () => {
  const {response} = messageFixture();
  for (const family of ['function','custom']) {
    const type = family === 'function' ? 'function_call' : 'custom_tool_call';
    const results = new Map([['call_a','ok']]);
    const call = {type,call_id:'call_a',name:'read',id:'item_a',status:'completed',
      ...(family === 'function' ? {arguments:'{}'} : {input:'Q'})};
    const saved = {...response,instructions:'Q',metadata:{},store:true,background:false,output:[call],
      tools:[],tool_choice:'auto',parallel_tool_calls:true,max_tool_calls:null};
    for (const request of [{instructions:'Q'}, {instructions:'Q',input:undefined}]) {
      const original = structuredClone(request);
      assert.throws(() => responseClientCalls(saved,{request}), ResponseStreamProtocolError);
      assert.throws(() => responseToolOutputs(saved,results,{request,responseId:'resp_a'}),
        ResponseStreamProtocolError);
      assert.deepEqual(request,original);
    }
    const tools = [{type:family,name:'read'}], echoed = {...saved,tools};
    const request = {instructions:'Q',tools};
    assert.deepEqual(responseClientCalls(echoed,{request}),[call]);
    assert.deepEqual(responseToolOutputs(echoed,results,{request,responseId:'resp_a'}),
      [{type:type+'_output',call_id:'call_a',output:'ok'}]);
    assert.ok(!Object.hasOwn(request,'input'));
    for (const partial of [{},{instructions:null},{temperature:null}]) {
      assert.deepEqual(responseClientCalls(saved,{request:partial}),[call]);
    }
  }
});

test('instructions only use an empty local catalog without changing the cursor', async () => {
  const {response,events} = messageFixture();
  const request = {instructions:'Q',stream:true}, original = structuredClone(request);
  const resource = {...response,instructions:'Q'};
  assert.equal(readResponseResource(resource,{request}),resource);
  for (const patch of [{metadata:{actor:'x'}},{background:true},{store:false},{tool_choice:'none'},
    {parallel_tool_calls:false},{max_tool_calls:1}]) {
    assert.throws(() => readResponseResource({...resource,...patch},{request}), ResponseStreamProtocolError);
  }
  const cursor = new ResponseStreamCursor(), first = {...events[0],sequence_number:0};
  await assert.rejects(readResponseTerminal([first],{cursor,request}), /before a terminal/);
  await assert.rejects(readResponseTerminal([],{cursor,request:{...request,input:[]}}), /changed on resume/);
  assert.equal(cursor.sequence_number,0);
  assert.deepEqual(request,original);
});

test('foreground stream can start with instructions or history', async () => {
  const {response, events} = messageFixture();
  const saved = {...response, background:false, store:true, metadata:{}, tool_choice:'auto',
    parallel_tool_calls:true, max_tool_calls:null, tools:[]};
  const call = {type:'function_call', id:'fc_one', name:'read', arguments:'{}',
    call_id:'call_one', status:'completed'};
  for (const source of [{instructions:'Q'}, {previous_response_id:'resp_prev'},
    {conversation:{id:'conv_prev'}}]) {
    const request = {stream:true,...source}, original = structuredClone(request);
    const base = {...saved,...source};
    const patches = [{metadata:{actor:'other'}}, {tool_choice:'none'}, {parallel_tool_calls:false},
      {max_tool_calls:1}, {prompt:{id:'pmpt_extra',version:'1'}}];
    if (source.instructions) patches.push({previous_response_id:'resp_extra'},
      {conversation:{id:'conv_extra'}}, {output:[call]});
    const read = reply => readResponseTerminal(events.slice(0,1), {request,retrieveStored:async () => reply});
    assert.equal(await read(base),base);
    for (const patch of patches) await assert.rejects(read({...base,...patch}), ResponseStreamProtocolError);
    assert.deepEqual(request,original);
  }
});

test('fresh input binds operation defaults before delivery', () => {
  const {response} = messageFixture();
  for (const request of [{input:'Q'}, {model:'q',input:[]}, {model:'q',previous_response_id:'resp_prior'}]) {
    const saved = {...response, model:'q', metadata:{}, store:true, background:false,
      previous_response_id:request.previous_response_id ?? null, tool_choice:'auto', tools:[]};
    assert.equal(readResponseResource(saved, {request}), saved);
    for (const patch of [{metadata:{actor:'x'}}, {background:true}, {store:false},
                        {tool_choice:'none'}, {tools:[{type:'function',name:'read'}]}]) {
      assert.throws(() => readResponseResource({...saved, ...patch}, {request}), ResponseStreamProtocolError);
    }
    assert.equal(readResponseResource(saved, {request:{...request, background:null, metadata:null, store:null}}), saved);
  }
});

test('fresh projection keeps stricter local tool limits', async () => {
  const {response} = messageFixture();
  for (const source of [{model:'q',input:'Q'}, {instructions:'Q'}]) {
    const partial = {...response, model:'q', instructions:source.instructions, parallel_tool_calls:true, max_tool_calls:64};
    const request = {...source, parallel_tool_calls:false, max_tool_calls:1};
    assert.equal(readResponseResource(partial,{request}), partial);
    assert.equal(readResponseResource({...partial,max_tool_calls:null},{request}).output, partial.output);
    assert.throws(() => readResponseResource({...partial,max_tool_calls:1},
      {request:{...source,max_tool_calls:2}}), /tool limits/);
    assert.throws(() => readResponseResource(partial,{request:source}), /tool limits/);
    await assert.rejects(readResponseTerminal([{type:'response.created',
      response:{id:'resp_a',max_tool_calls:64},sequence_number:0}], {
      request:{...request,stream:true}, retrieveStored:() => assert.fail('unexpected lookup'),
    }), /tool limits/);
  }
});

test('foreground rejects sparse queue and prior queued cursor', async () => {
  const snapshots = ['created','queued'].map((phase,i) => ({
    type:'response.' + phase, response:{id:'resp_a'}, sequence_number:i,
  }));
  const body = {input:'Q',stream:true};
  const unexpected = () => assert.fail('unexpected lookup');
  for (const request of [body,{stream:true,background:false},{stream:true,background:null}]) {
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(snapshots, {cursor,request,retrieveStored:unexpected}), /Queued/);
    assert.equal(cursor.sequence_number,0);
  }
  for (const request of [{stream:true,input:undefined},{...body,background:true}]) {
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(snapshots, {cursor,request}), /before a terminal/);
    assert.equal(cursor.sequence_number,1);
  }
  const local = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(snapshots, {cursor:local,request:body}), /Queued/);
  assert.equal(local.sequence_number,0);
  // Standalone 7f52e9106229 saved the same prefix at position 1.
  const token = 'q4t_rc1.1.0.queued.-.-.-.-.' +
    'd3ce5f3d785cfe081773f4914fbdb4e539ebe2c51c2d8b0207ee58bed5abb08c.' +
    '4ae5513bd18672717a726ddca6ad99ffeab4af1145b6689da6908dba4f14f492';
  const cursor = ResponseStreamCursor.fromCheckpoint(token, {key:Buffer.alloc(32), scope:'test', responseId:'resp_a'});
  await assert.rejects(readResponseTerminal([], {cursor,request:body,retrieveStored:unexpected}), /Queued/);
  assert.equal(cursor.sequence_number,1);
  const sdk = {responses:{retrieve:unexpected}};
  for (const replay of [resumeStoredResponse, replayStoredResponse]) {
    await assert.rejects(replay(sdk, body, {cursor}), /Queued/);
  }
});

test('stored replay rejects queue without status', async () => {
  const response = {id:'resp_a',background:false, store:true, metadata:{}};
  const snapshots = ['created','queued'].map((phase,i) => ({
    type:'response.' + phase, response, sequence_number:i,
  }));
  for (const id of ['resp_a', 'resp_other']) {
    snapshots[1].response = {...response,id};
    for (const replay of [resumeStoredResponse, replayStoredResponse]) {
      const cursor = new ResponseStreamCursor('resp_a');
      const sdk = {responses:{retrieve:async () => snapshots}};
      await assert.rejects(replay(sdk, {stream:true,input:'Q'}, {cursor}),
        {name:'ResponseStreamProtocolError', message:/Queued/, response_id:'resp_a'});
      assert.equal(cursor.response_id,'resp_a');
      assert.equal(cursor.sequence_number, replay === resumeStoredResponse ? 0 : null);
    }
  }
});

test('foreground prompt rejects queued snapshot before lookup', async () => {
  const first = promptFrames()[0], cursor = new ResponseStreamCursor();
  const request = {stream:true,prompt:{id:first.response.prompt.id}};
  await assert.rejects(readResponseTerminal([first], {cursor, request,
    retrieveStored:() => assert.fail('unexpected lookup')}), /Queued/);
  assert.equal(cursor.sequence_number,null);
});

test('background lookup freezes settings before iterating', async () => {
  const { response, events } = messageFixture();
  const settings = {background: true, store: false, metadata: {client: 'a'}, temperature: 0,
    top_p: 0.5, instructions: '查表', max_output_tokens: 20};
  const saved = {...response, ...settings, status: 'cancelled', output: []};
  for (const patch of [null, {store: true}, {background: false}, {metadata: {client: 'b'}},
    {temperature: true}, {max_output_tokens: 10}, {top_p: 1}, {instructions: '改写'}]) {
    const request = {stream: true, ...structuredClone(settings)};
    async function* stream() {
      request.metadata.client = 'b';
      request.max_output_tokens = 10;
      yield events[0];
    }
    const read = readResponseTerminal(stream(), {request, retrieveStored: async id => {
      assert.equal(id, 'resp_a');
      return {...saved, ...patch};
    }});
    if (patch) await assert.rejects(read, ResponseStreamProtocolError);
    else assert.deepEqual(await read, saved);
  }
});

test('reasoning summary stays replayable through an asynchronous lookup', async () => {
  const position = { output_index: 0, item_id: 'rs', summary_index: 0 };
  const part = { type: 'summary_text', text: '片段🌱' };
  const item = { type: 'reasoning', id: 'rs', status: 'completed', summary: [part] };
  const response = { object: 'response', id: 'resp_a', status: 'completed', output: [item] };
  const events = [
    { ...position, type: 'response.reasoning_summary_text.delta', delta: '🌱' },
    { ...position, type: 'response.reasoning_summary_text.done', text: part.text },
    { ...position, type: 'response.reasoning_summary_part.done', part },
    { type: 'response.output_item.done', output_index: 0, item },
    { type: 'response.completed', response },
  ].map((event, i) => ({ ...event, sequence_number: i + 6 }));
  const cursor = new ResponseStreamCursor('resp_a', 5);
  const request = { stream: true };
  await assert.rejects(readResponseTerminal([{ ...events[0], delta: 'wrong' }], { request, cursor,
    async retrieveStored(id) { assert.equal(id, response.id); return response; },
  }), ResponseStreamProtocolError);
  for (const [slot, patch] of [[0, { summary_index: true }], [1, { text: 'other' }],
    [2, { part: { ...part, type: 'reasoning_text' } }], [3, { item: { ...item, status: 'in_progress' } }]]) {
    const copy = events.slice();
    copy[slot] = { ...copy[slot], ...patch };
    await assert.rejects(readResponseTerminal(copy, { request, cursor }), ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number, 5);
  }
  assert.equal(await readResponseTerminal(events, { request, cursor }), response);
  assert.equal(cursor.sequence_number, 10);
});

test('sandbox uses Unicode offsets and decodes exactly once', async () => {
  const { events, response } = messageFixture();
  const marker = 'sandbox:/mnt/data/报告%2F%F0%9F%8C%B1%20%2520.txt';
  const ref = { type: 'container_file_citation', container_id: 'box', file_id: 'f',
    filename: '🌱 %20.txt', start_index: 3, end_index: 3 + [...marker].length };
  const part = response.output[1].content[0];
  Object.assign(part, { text: '证😀(' + marker + ')', annotations: [ref] });
  response.output[0] = { type: 'code_interpreter_call', id: 'ci', code: 'pass', outputs: null,
    container_id: 'box', status: 'completed' };
  assert.equal(readResponseResource(response), response);
  const second = marker.replace('%2F', '/');
  part.text += ' ' + second;
  const again = { ...ref, start_index: [...part.text].length - [...second].length, end_index: [...part.text].length };
  part.annotations.push(again);
  assert.equal(readResponseResource(response), response);
  for (const patch of [{ file_id: 'other' }, { start_index: 3, end_index: ref.end_index },
    { container_id: 'missing' }, { filename: '../report' }]) {
    part.annotations[1] = { ...again, ...patch };
    assert.throws(() => readResponseResource(response), ResponseStreamProtocolError);
  }
  part.annotations = [ref];
  for (const path of ['%FF', 'broken%', 'broken%1', 'a%0A', '../x', 'a/%2e%2e/x', 'a//b', 'a:b', 'a\\b',
    'a%00b', 'a%2fb/', 'a b', 'x'.repeat(1025), 'other.txt']) {
    part.text = '证😀(sandbox:/mnt/data/' + path + ')';
    ref.end_index = [...part.text].length - 1;
    ref.filename = path === 'other.txt' ? 'expected.txt' : path.split('/').at(-1) || 'b';
    assert.throws(() => readResponseResource(response), ResponseStreamProtocolError);
  }
  part.text = 'sandbox:/mnt/data/' + '界'.repeat(340) + '.txt';
  Object.assign(ref, { filename: '界'.repeat(340) + '.txt', start_index: 0, end_index: [...part.text].length });
  assert.equal(readResponseResource(response), response);
  part.text += 'x';
  assert.throws(() => readResponseResource(response), ResponseStreamProtocolError);
  part.text = part.text.slice(0, -1);
  const cursor = new ResponseStreamCursor('resp_a');
  ref.container_id = 'unrelated';
  await assert.rejects(readResponseTerminal([events[0], { type: 'response.completed', sequence_number: 1, response }],
    { cursor }), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 0);
});

test('container source must precede the message and survive recovery', async () => {
  const { events, response } = messageFixture();
  const url = 'sandbox:/mnt/data/report.txt';
  const ref = { type: 'container_file_citation', container_id: 'box', file_id: 'f',
    filename: 'report.txt', start_index: 0, end_index: url.length };
  const message = response.output[1];
  Object.assign(message.content[0], { text: url, annotations: [ref] });
  const caller = { type: 'program', caller_id: 'parent' };
  const call = { type: 'shell_call', id: 'sh', call_id: 'c', caller, status: 'completed',
    action: { commands: ['pwd'] }, environment: { type: 'container_reference', container_id: 'box' } };
  const result = { type: 'shell_call_output', id: 'out', call_id: 'c', caller, status: 'completed',
    output: [{ stdout: 'ok', stderr: '', outcome: { type: 'exit', exit_code: 0 } }] };
  const parent = { type: 'program_output', call_id: 'parent', id: 'po', status: 'completed', result: url };
  const program = { type: 'program', id: 'p', call_id: 'parent', code: 'text(42)', fingerprint: 'seal' };
  response.output = [result, parent, message];
  const request = { input: [program, call] };
  assert.equal(readResponseResource(response, { request }), response);
  assert.equal(readResponseResource(response), response);
  for (const output of [[message, call, result, parent], [call, message], [result, message],
    [{ ...call, environment: { type: 'local' } }, result, parent, message],
    [result, { ...parent, call_id: 'other' }, message]]) {
    assert.throws(() => readResponseResource({ ...response, output }), ResponseStreamProtocolError);
  }
  async function* frames() {
    call.environment.container_id = 'changed';
    yield events[0];
  }
  assert.equal(await readResponseTerminal(frames(), { request, retrieveStored: () => response }), response);
  assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
  message.content.push({ type: 'output_text', text: url, annotations: [{ ...ref, container_id: 'other' }] });
  assert.throws(() => readResponseResource(response), ResponseStreamProtocolError);
});

test('citation URI in terminal stream and retrieval', async () => {
  const { events, request, response } = messageFixture();
  const ref = { type: 'url_citation', url: 'x:' + '界'.repeat(2730), title: '来源', start_index: 1, end_index: 3 };
  events[5].part.annotations = [ref];
  response.output[1].content[0].annotations = [ref];
  events.splice(4, 0, { type: 'response.output_text.annotation.added', item_id: 'msg_a',
    output_index: 1, content_index: 0, annotation_index: 0, annotation: ref });
  events.forEach((event, index) => { event.sequence_number = index; });
  assert.equal(await readResponseTerminal(events, { request }), response);
  assert.equal(readResponseResource(response, { request }), response);
  for (const bad of [ref.url + 'a', '../docs', 'x:y\n', 'a_b:c', '1x:a', 'x:\x7f']) {
    ref.url = bad;
    await assert.rejects(readResponseTerminal(events, { request }), ResponseStreamProtocolError);
    assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
    const cursor = new ResponseStreamCursor('resp_a', 3);
    await assert.rejects(readResponseTerminal([events[4]], { request, cursor, retrieveStored: () => response }),
      ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number, 3);
  }
});

test('projected citations bind position, owner and stored text', async () => {
  const { events, request, response } = messageFixture();
  const ref = { type: 'url_citation', url: 'https://q4t.invalid/a', title: '原文', start_index: 1, end_index: 3 };
  response.output[1].content[0].annotations = [ref];
  events[5].part.annotations = [ref];
  const notice = { type: 'response.output_text.annotation.added', output_index: 1, content_index: 0,
    annotation_index: 0, item_id: 'msg_a', annotation: { ...ref } };
  events.splice(4, 0, notice);
  events.forEach((event, index) => { event.sequence_number = index; });
  assert.equal(await readResponseTerminal(events), response);
  assert.equal(readResponseResource(response), response);
  for (const patch of [{ item_id: 'msg_b' }, { output_index: 0 }, { content_index: 1 },
    { annotation_index: 2 ** 40 }, { annotation_index: true },
    { annotation: { ...ref, url: 'doc:other' } }, { annotation: { ...ref, title: 'changed' } }]) {
    const cursor = new ResponseStreamCursor('resp_a', 3);
    await assert.rejects(readResponseTerminal([{ ...notice, ...patch }], { cursor, retrieveStored: () => response }),
      ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number, 3);
  }
  const saved = structuredClone(response);
  saved.output[1].content[0].annotations = [];
  const cursor = new ResponseStreamCursor('resp_a', 3);
  await assert.rejects(readResponseTerminal([notice], { cursor, retrieveStored: async () => saved }),
    ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 3);
  for (const index of [6, events.length - 2]) {
    const altered = structuredClone(events);
    const frame = altered[index] = structuredClone(altered[index]);
    (frame.part ?? frame.item.content[0]).annotations[0].title = 'changed';
    await assert.rejects(readResponseTerminal(altered), ResponseStreamProtocolError);
  }
  ref.end_index = 4;
  for (const status of ['completed', 'incomplete']) {
    for (const original of [undefined, request]) {
      assert.throws(() => readResponseResource({ ...response, status }, { request: original }), ResponseStreamProtocolError);
    }
  }
  Object.assign(ref, { end_index: 3, url: 'relative' });
  assert.throws(() => responseClientCalls(response), ResponseStreamProtocolError);
});

test('multiple annotations count Unicode code points', async () => {
  const { events, request, response } = messageFixture();
  const path = { type: 'file_path', file_id: 'f1', index: 1 };
  const url = { type: 'url_citation', url: 'https://q4t.invalid/', title: '资料', start_index: 1, end_index: 3 };
  const refs = [path, url];
  events[5].part.annotations = refs;
  response.output[1].content[0].annotations = refs;
  events.splice(4, 0, ...refs.map((annotation, annotation_index) => ({
    type: 'response.output_text.annotation.added', item_id: 'msg_a', output_index: 1, content_index: 0,
    annotation_index, annotation,
  })));
  events.forEach((event, n) => { event.sequence_number = n; });
  assert.equal(await readResponseTerminal(events, { request }), response);
  for (const [ref, patch] of [[path, { index: false }], [path, { file_id: '' }],
    [url, { end_index: 4 }], [url, { start_index: 3 }], [url, { title: '\udfff' }]]) {
    // Corrupt every copy, including the terminal resource.
    const saved = { ...ref };
    Object.assign(ref, patch);
    await assert.rejects(readResponseTerminal(events, { request }), ResponseStreamProtocolError);
    Object.assign(ref, saved);
  }
  const cursor = new ResponseStreamCursor('resp_a', 3);
  await assert.rejects(readResponseTerminal([{ ...events[4], annotation_index: true }],
    { request, cursor, retrieveStored: () => response }), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 3);
});

function interleaved() {
  const fixture = messageFixture();
  const { events, response } = fixture;
  const text = '答🌱案';
  const annotations = [
    { type: 'file_citation', file_id: 'f', filename: '笔记', index: 2 },
    { type: 'url_citation', url: 'https://q4t.invalid/', title: '来源', start_index: 1, end_index: 3 },
  ];
  events[4].text = text;
  for (const part of [events[5].part, response.output[1].content[0]]) Object.assign(part, { text, annotations });
  const delta = events[3];
  const position = { type: 'response.output_text.annotation.added', item_id: 'msg_a', output_index: 1, content_index: 0 };
  events.splice(3, 1, { ...delta, delta: '答🌱' },
    { ...position, annotation_index: 0, annotation: annotations[0] },
    { ...delta, delta: '案' }, { ...position, annotation_index: 1, annotation: annotations[1] });
  events.forEach((event, index) => { event.sequence_number = index; });
  return { ...fixture, annotations };
}

test('interleaved citations survive each resume and stored prefix', async () => {
  const { events, response, request } = interleaved();
  for (let start = 3; start <= 7; start++) {
    const cursor = new ResponseStreamCursor('resp_a', start - 1);
    assert.equal(await readResponseTerminal(events.slice(start), { request, cursor }), response);
    assert.equal(cursor.sequence_number, events.length - 1);
    assert.equal(await readResponseTerminal(events.slice(0, start), { request, retrieveStored: () => response }), response);
  }
});

test('a citation must fit emitted code points even across resume', async () => {
  const { events, response, request, annotations } = interleaved();
  annotations[0].index = 3; // Only two characters, three UTF-16 code units so far.
  for (const start of [0, 4, 5]) {
    const cursor = start ? new ResponseStreamCursor('resp_a', start - 1) : new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(events.slice(start), { request, cursor }), ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number, Math.max(0, start - 1));
  }
  await assert.rejects(readResponseTerminal(events.slice(0, 5), { request, retrieveStored: () => response }),
    ResponseStreamProtocolError);
});

test('interleaved citations keep identity, number and order', async () => {
  const { events, request } = interleaved();
  for (const patch of [{ annotation_index: 0 }, { annotation_index: 2 },
    { annotation: { ...events[6].annotation, title: 'other' } }]) {
    const changed = events.slice();
    changed[6] = { ...events[6], ...patch };
    await assert.rejects(readResponseTerminal(changed, { request }), ResponseStreamProtocolError);
  }
});

test('agent identity must match message and stored lookup', async () => {
  const { events, response, request } = messageFixture();
  const speaker = { agent_name: 'reader' };
  for (const event of events.slice(1, -1)) {
    event.agent = speaker;
    if (event.item) event.item.agent = speaker;
  }
  assert.equal(await readResponseTerminal(events, { request }), response);
  for (const agent of [null, {}, { agent_name: '' }, { agent_name: 'other' }]) {
    const cursor = new ResponseStreamCursor('resp_a', 2);
    await assert.rejects(readResponseTerminal([{ ...events[3], agent }],
      { request, cursor, retrieveStored: () => response }), ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number, 2);
  }
});

test('reasoning projection uses creation and lookup selectors', () => {
  const selected = ['reasoning.encrypted_content'];
  const item = { id: 'rs', type: 'reasoning', status: 'completed', summary: [],
    content: [{ type: 'reasoning_text', text: '✓' }] };
  const clear = { ...usageFixture(), output: [item] };
  const sealed = { ...clear, output: [{ ...item, encrypted_content: 'opaque' }] };
  for (const [include, retrievalInclude, expected] of [[selected, undefined, sealed], [selected, [], clear],
    [[], selected, clear], [selected, selected, sealed]]) {
    const opts = { request: { include }, retrievalInclude };
    assert.equal(readResponseResource(expected, opts), expected);
    assert.throws(() => readResponseResource(expected === sealed ? clear : sealed, opts), /reasoning projection/);
  }
  const partial = { ...sealed, status: 'incomplete' };
  assert.equal(readResponseResource(partial, { request: {} }), partial);
});

test('a conflicting visible answer keeps the whole message replayable', async () => {
  const { events, request, response } = messageFixture();
  for (const change of [{ delta: 'other' }, { delta: '\ud800' }, { content_index: true },
    { item_id: 'msg_b' }, { output_index: 0 }]) {
    const cursor = new ResponseStreamCursor();
    const modified = events.slice();
    modified[3] = { ...events[3], ...change };
    await assert.rejects(readResponseTerminal(modified, { cursor, request }), ResponseStreamProtocolError);
    assert.equal(cursor.response_id, 'resp_a');
    assert.equal(cursor.sequence_number, 0);
    assert.equal(await readResponseTerminal(events.slice(1), { cursor, request }), response);
    assert.equal(cursor.sequence_number, 11);
  }
});

test('partial refusal lookup and legacy cursor', async () => {
  const { events, request, response } = messageFixture();
  const cursor = new ResponseStreamCursor();
  const prefix = [...events.slice(0, 7), { ...events[7], delta: '接受' }];
  await assert.rejects(readResponseTerminal(prefix, { cursor, request,
    retrieveStored(id) { assert.equal(id, 'resp_a'); return response; }
  }), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 0);
  const saved = new ResponseStreamCursor('resp_a', 8);
  assert.equal(await readResponseTerminal(events.slice(9), { cursor: saved, request }), response);
});

test('interrupted generation can retain partial text', async () => {
  const { events, request, response } = messageFixture();
  response.status = 'incomplete';
  const prefix = [...events.slice(0, 4), { type: 'response.incomplete', response }];
  await assert.rejects(readResponseTerminal(prefix, { request }), ResponseStreamProtocolError);
  prefix.at(-1).sequence_number = 4;
  assert.equal(await readResponseTerminal(prefix, { request }), response);
  prefix[3].delta = 'wrong';
  await assert.rejects(readResponseTerminal(prefix, { request }), ResponseStreamProtocolError);
});

test('text status is bound at open, close and lookup', async () => {
  const { events, response, request } = messageFixture();
  events[1].item.status = 'in_progress';
  response.output[1].status = 'completed';
  assert.equal(await readResponseTerminal(events, { request }), response);
  for (const [at, status] of [[1, 'completed'], [-2, 'incomplete']]) {
    const frames = structuredClone(events);
    frames.at(at).item = { ...frames.at(at).item, status };
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(frames.slice(0, -1), { cursor, request, retrieveStored: () => response }),
      ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number, 0);
  }
});

test('a completed turn allows a truncated child only', () => {
  const { response } = messageFixture();
  const item = response.output[1];
  item.status = 'incomplete';
  for (const change of [{}, { agent: { agent_name: 'root' } }, { agent: {} }]) {
    assert.throws(() => readResponseResource({ ...response, output: [{ ...item, ...change }] }),
      ResponseStreamProtocolError);
  }
  item.agent = { agent_name: 'root/reader' };
  assert.equal(readResponseResource(response), response);
  item.status = 'in_progress';
  assert.throws(() => readResponseResource(response), ResponseStreamProtocolError);
  for (const status of ['failed', 'cancelled']) readResponseResource({ ...response, status });
});

test('truncated summary end is bound to the terminal', async () => {
  const part = { type: 'summary_text', text: '部分' };
  const item = { type: 'reasoning', id: 'rs', status: 'incomplete', summary: [part] };
  const { response, request } = messageFixture();
  Object.assign(response, { status: 'incomplete', output: [item] });
  const frames = [
    { type: 'response.reasoning_summary_part.done', output_index: 0, item_id: 'rs',
      summary_index: 0, part, sequence_number: 7, status: 'incomplete' },
    { type: 'response.output_item.done', output_index: 0, sequence_number: 8, item },
    { type: 'response.incomplete', sequence_number: 9, response },
  ];
  const position = () => new ResponseStreamCursor(response.id, 6);
  assert.equal(await readResponseTerminal(frames, { request, cursor: position() }), response);
  for (const status of [null, 'completed']) {
    frames[0].status = status;
    const cursor = position();
    await assert.rejects(readResponseTerminal(frames, { request, cursor }), ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number, 6);
  }
});

function probabilityFixture() {
  const fixture = messageFixture();
  const { request, response, events } = fixture;
  request.include = ['message.output_text.logprobs'];
  const rows = [{ token: '�', logprob: -0.25, top_logprobs: [] },
    { token: '�\n', logprob: -1, top_logprobs: [] }];
  events[2].part.logprobs = [];
  for (const i of [3, 4]) events[i].logprobs = structuredClone(rows);
  const full = [{ ...rows[0], bytes: [240, 159] }, { ...rows[1], bytes: [140, 177] }];
  events[5].part.logprobs = structuredClone(full);
  response.output[1].content[0].logprobs = full;
  events[10].item = structuredClone(response.output[1]);
  return fixture;
}

test('a bad probability snapshot cannot advance the replay cursor', async () => {
  const { request, response, events } = probabilityFixture();
  for (const index of [3, 4, 5, 10, 11]) {
    const broken = structuredClone(events);
    const event = broken[index];
    if (index < 5) event.logprobs[1].logprob = -2;
    else if (index === 5) event.part.logprobs[1].bytes = [141, 177];
    else (event.item ?? event.response.output[1]).content[0].logprobs.reverse();
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(broken, { cursor, request }), ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number, 0);
    assert.equal(await readResponseTerminal(events.slice(1), { cursor, request }), response);
    assert.equal(cursor.sequence_number, 11);
  }
});

test('truncation does not waive comparison of received scores', async () => {
  const { request, response, events } = probabilityFixture();
  response.status = 'incomplete';
  events.at(-1).type = 'response.incomplete';
  assert.equal(await readResponseTerminal(events, { request }), response);
  for (const at of [3, 4, 11]) {
    const frames = structuredClone(events);
    if (at < 11) frames[at].logprobs[0].logprob = -5;
    else frames[at].response.output[1].content[0].logprobs[0].bytes = [55];
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(frames, { cursor, request }), /logprobs/);
    assert.equal(cursor.sequence_number, 0);
  }
});

test('stored probabilities are checked before the SDK can expose a tool', async () => {
  const tools = [{type:'function', name:'read'}];
  const include = ['message.output_text.logprobs'];
  const request = {input:'Q', tools, include};
  const call = {type:'function_call', id:'f', name:'read', arguments:'{}', call_id:'cid'};
  const token = {token:'x', logprob:'score', bytes:['byte'], top_logprobs:[]};
  const part = {type:'output_text', text:'x', logprobs:[token], annotations:[]};
  const item = {type:'message', role:'assistant', id:'m', status:'completed', content:[part]};
  const reply = {id:'resp_a', object:'response', status:'completed', store:true, background:false,
    metadata:{}, tools, tool_choice:'auto', parallel_tool_calls:true, max_tool_calls:null, output:[item,call]};
  for (const [score,byte,valid] of [
    ['-0.0','120.0',true], ['-5e-324','120',true], ['-0.34567890123456789','120',true],
    ['1e-400','120',false], ['-1e-400','120',false], ['-1e400','120',false],
    ['-1','120.00000000000000001',false], ['-1','"120"',false], ['false','120',false],
  ]) {
    const raw = JSON.stringify(reply).replace('"score"',score).replace('"byte"',byte);
    const client = {responses:{retrieve:() => compactRequest(JSON.parse(raw),raw)}};
    const result = retrieveStoredResponse(client,request,{responseId:reply.id,retrievalInclude:include});
    if (valid) {
      assert.deepEqual(responseClientCalls(await result, {request, retrievalInclude:include}),[call]);
    } else {
      await assert.rejects(result,/Invalid recovery HTTP response/);
    }
  }
});

test('probability projections preserve split UTF-8 and reject malformed rows', () => {
  const { request, response } = probabilityFixture();
  assert.equal(readResponseResource(response, { request }), response);
  for (const changes of [{ logprob: true }, { logprob: -Infinity }, { logprob: NaN }, { logprob: 0.5 },
    { token: '\ud800' }, { bytes: [true] }, { bytes: [256] }, { bytes: null },
    { top_logprobs: [{ token: 'x', logprob: -1, bytes: [120] }] }]) {
    const broken = structuredClone(response);
    Object.assign(broken.output[1].content[0].logprobs[0], changes);
    assert.throws(() => readResponseResource(broken, { request }), ResponseStreamProtocolError);
  }
  const opts = { request, retrievalInclude: [] };
  assert.throws(() => readResponseResource(response, opts), ResponseStreamProtocolError);
  response.output[1].content[0].logprobs = [];
  assert.equal(readResponseResource(response, opts), response);
  assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
});

test('async lookup uses the initial score options and original delta', async () => {
  const { request, response, events } = probabilityFixture();
  events[3].logprobs[0].logprob = -4;
  async function* prefix() {
    request.include.length = 0;
    yield* events.slice(0, 4);
    events[3].logprobs[0].logprob = -0.25;
  }
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(prefix(), { cursor, request,
    retrieveStored: async () => response }), /terminal logprobs/);
  assert.equal(cursor.sequence_number, 0);
});

test('invalid score controls and non-text output do not impersonate probability data', async () => {
  const { response, events } = messageFixture();
  for (const top_logprobs of [true, -1, 21, 0.5, '2']) {
    assert.throws(() => readResponseResource(response, { request: { top_logprobs } }), ResponseStreamProtocolError);
  }
  assert.throws(() => readResponseResource(response, { retrievalInclude: [] }), ResponseStreamProtocolError);
  const request = { stream: true, top_logprobs: 2 };
  events[0].response.top_logprobs = 1;
  await assert.rejects(readResponseTerminal(events.slice(0, 1), {
    request, retrieveStored: () => assert.fail('late rejection') }), ResponseStreamProtocolError);
  const result = { ...response, top_logprobs: 2, output: [{ type: 'message', role: 'assistant',
    content: [{ type: 'refusal', refusal: 'no' }] }] };
  assert.equal(readResponseResource(result, { request }), result);
  result.output[0].content[0].logprobs = [{}];
  assert.throws(() => readResponseResource(result, { request }), ResponseStreamProtocolError);
  readResponseResource({ ...response, status: 'incomplete' }, { request });
});

function actions() {
  const patch = { type: 'apply_patch_call', id: 'a', call_id: 'pa', status: 'completed',
    operation: { type: 'update_file', path: '说明', diff: '+x' } };
  const local = { type: 'local_shell_call', id: 'b', call_id: 'lb', status: 'completed',
    action: { type: 'exec', command: ['read', ''], env: { LANG: 'zh' }, user: 'test',
      working_directory: '.', timeout_ms: 100 } };
  const request = { input: 'go', tools: [{ type: 'apply_patch' }, { type: 'local_shell' }] };
  const response = (...output) => ({ object: 'response', id: 'resp', status: 'completed', output });
  return { patch, local, request, response };
}

test('unbound action receipts block delivery and resume', async () => {
  const {response} = actions();
  const call = {id:'f',type:'function_call',name:'lookup',call_id:'new',arguments:'{}'};
  const message = {type:'message',role:'assistant',status:'completed',content:[{type:'output_text',text:'{}'}]};
  const request = {input:'lookup',tools:[{type:'function',name:'lookup'}]};
  for (const result of [{type:'apply_patch_call_output',status:'failed',output:null},
    {type:'local_shell_call_output',output:'ok'},
    {type:'computer_call_output',status:'completed',output:{type:'computer_screenshot',file_id:'file_1'}}]) {
    const row = {...result,id:'done',call_id:'unknown'}, resource = response(call,row);
    const opts = {request,responseId:'resp'};
    assert.throws(() => responseClientCalls(resource,opts),/historical tool result/);
    assert.throws(() => responseToolOutputs(resource,new Map([['new','42']]),opts),/historical tool result/);
    const typed = {request:{...request,text:{format:{type:'json_object'}}}};
    const answer = response(row,message);
    assert.throws(() => responseStructuredText(answer,typed),/historical tool result/);
    const cursor = new ResponseStreamCursor('resp',2);
    const event = {type:'response.completed',response:answer,sequence_number:3};
    await assert.rejects(readResponseTerminal([event],{...typed,cursor}),/historical tool result/);
    assert.deepEqual([cursor.sequence_number,cursor.terminal],[2,false]);
  }
});

test('interruption binds actual results and keeps diagnostics', () => {
  const {patch,local,response} = actions();
  const edit = {type:'apply_patch_call_output',id:'p',call_id:'pa',status:'failed'};
  const shell = {type:'local_shell_call_output',id:'l',call_id:'lb',output:'done'};
  const request = {input:[patch,edit,local,shell]};
  const marker = {type:'custom_tool_call_output',status:'incomplete'};
  for (const status of ['failed','incomplete','cancelled']) {
    const good = {...response(edit,shell,marker,{diagnostic:'stop'}),status};
    assert.equal(readResponseResource(good,{request}),good);
    assert.deepEqual(responseClientCalls(good,{request}),[]);
    for (const output of [[{...edit,output:null}],[{...edit,call_id:'other'}],[shell,{...shell,id:'dup'}],
                          [{...shell,output:'changed'}],[{...marker,status:'completed'}]]) {
      assert.throws(() => readResponseResource({...good,output},{request}),ResponseStreamProtocolError);
    }
  }
});

test('incomplete history cannot own a new call on interruption', async () => {
  const {response} = actions();
  const request = {input:[{type:'item_reference',id:'unknown'}]};
  const call = {type:'function_call',id:'a',name:'lookup',arguments:'{}',call_id:'c',status:'completed'};
  const result = {type:'function_call_output',id:'b',call_id:'c',status:'completed',output:'ok'};
  for (const status of ['failed','incomplete','cancelled']) {
    const good = {...response(call,{...result,call_id:'prior'}),status};
    assert.equal(readResponseResource(good,{request}),good);
    const marker = {type:'function_call',status:'incomplete'};
    readResponseResource({...good,output:[marker,marker,result]},{request});
    for (const current of [call,{...call,status:'incomplete',arguments:'{'}]) {
      for (const output of [[current,result],[result,current]]) {
        const value = {...good,output};
        assert.throws(() => readResponseResource(value,{request}),/action conflicts/);
        if (status !== 'cancelled') {
          const cursor = new ResponseStreamCursor('resp',2);
          const event = {type:'response.'+status,response:value,sequence_number:3};
          await assert.rejects(readResponseTerminal([event],{request,cursor}),/action conflicts/);
          assert.deepEqual([cursor.sequence_number,cursor.terminal],[2,false]);
        }
      }
    }
  }
});

test('opaque local results cannot occupy this turn’s local aliases', () => {
  const {local,response} = actions();
  const request = {input:[{type:'item_reference',id:'opaque'}],tools:[{type:'local_shell'}]};
  const old = {type:'local_shell_call_output',id:'old',call_id:'other',output:'ok'};
  const fn = {...old,type:'function_call_output',call_id:local.id,status:'completed'};
  for (const status of ['completed','failed','incomplete','cancelled']) {
    const value = {...response(local,old),status};
    assert.equal(readResponseResource(value,{request}),value);
    readResponseResource({...value,output:[fn,local]},{request});
    for (const bad of [{...old,call_id:local.id},{...old,id:local.call_id}]) {
      for (const output of [[local,bad],[bad,local]]) {
        assert.throws(() => readResponseResource({...value,output},{request}),/action conflicts/);
      }
    }
  }
});

test('patch results in resolved history preserve optional output', () => {
  const {patch,response} = actions();
  const row = {type:'apply_patch_call_output',id:'out',call_id:'pa',status:'failed'};
  const variants = [row,{...row,output:null},{...row,output:''}];
  const request = {input:[{type:'item_reference',id:'a'},{type:'item_reference',id:'out'}]};
  for (const prior of variants) {
    const options = {request,toolHistory:{referenced_items:[patch,prior]}};
    for (const item of variants) {
      const resource = response(item);
      const run = () => readResponseResource(resource,options);
      if (item === prior) assert.equal(run(),resource);
      else assert.throws(run,/historical tool result/);
    }
  }
});

test('actions cannot take a visible item ID or drop their program caller', () => {
  const {patch:direct,response} = actions();
  const patch = {...direct,caller:{type:'program',caller_id:'p'}};
  const call = {id:'f',type:'function_call',name:'lookup',call_id:'new',arguments:'{}'};
  const row = {type:'apply_patch_call_output',id:'out',call_id:'pa',status:'failed'};
  const bound = {...row,caller:patch.caller};
  const message = {type:'message',role:'user',id:'msg',status:'completed',content:[{type:'input_text',text:'help'}]};
  const ref = {type:'item_reference',id:'out'};
  for (const [input,item] of [[[patch],row],[[patch,bound],{...row,caller:null}],
    [[patch],{...bound,id:'a'}],[[patch,message],{...bound,id:'msg'}],[[direct,ref,message],{...row,id:'msg'}]]) {
    const resource = response(call,item);
    const opts = {request:{input,tools:[{type:'function',name:'lookup'}]},responseId:'resp'};
    assert.throws(() => responseClientCalls(resource,opts),/historical tool result/);
    assert.throws(() => responseToolOutputs(resource,new Map([['new','42']]),opts),/historical tool result/);
  }
  const resource = response(bound);
  assert.equal(readResponseResource(resource,{request:{input:[patch,ref]}}),resource);
});

test('local results must resolve both visible aliases', () => {
  const {local,response} = actions();
  const second = {...local,id:'c',call_id:'lc'};
  const legacy = {type:'local_shell_call_output',id:local.id,output:'ok'};
  const request = {input:[local,legacy,second]};
  for (const call_id of [local.call_id,local.id]) {
    const resource = response({...legacy,call_id});
    assert.equal(readResponseResource(resource,{request}),resource);
  }
  for (const change of [{id:'c',call_id:local.call_id},{id:local.id,call_id:'lc'},
    {id:'q',call_id:local.id},{id:'q',call_id:local.call_id},{call_id:local.id,output:'changed'}]) {
    assert.throws(() => readResponseResource(response({...legacy,...change}),{request}),/historical tool result/);
  }
  const dup = response({...legacy,call_id:local.id},{...legacy,id:'q',call_id:local.call_id});
  assert.throws(() => readResponseResource(dup,{request}),/historical tool result/);
});

test('computer results follow the retrieval projection', () => {
  const {response} = actions();
  const selector = 'computer_call_output.output.image_url';
  const call = {type:'computer_call',id:'screen',call_id:'old',status:'completed'};
  const shot = {type:'computer_screenshot',image_url:'data:image/png;base64,AA=='};
  const receipt = {type:'computer_call_output',id:'o',call_id:'old',output:shot};
  const visible = {...receipt,status:'completed'};
  const hidden = {...visible,output:{type:'computer_screenshot'}};
  const request = {input:[call,receipt],include:[selector]};
  const restored = response(visible);
  const cancel = {request:{...request,include:[]},retrievalInclude:cancellationInclude};
  assert.equal(readResponseResource(restored,cancel),restored);
  assert.throws(() => readResponseResource(response(hidden),cancel),/historical tool result/);
  assert.throws(() => readResponseResource(restored,{request:{...request,input:[call,hidden]}}),/historical tool result/);
  const ref = {type:'item_reference',id:'o'};
  assert.equal(readResponseResource(restored,{request:{...request,input:[call,ref]},
    toolHistory:{referenced_items:[hidden]}}),restored);
  for (const [row,retrievalInclude,ok] of [[visible,undefined,true],[hidden,[],true],[visible,[],false],
    [hidden,[selector],false],[{...visible,status:'failed'},undefined,false],
    [{...visible,output:{...shot,image_url:'other'}},undefined,false],
    [{...hidden,output:{...hidden.output,file_id:'file_2'}},[],false]]) {
    const resource = response(row);
    const run = () => readResponseResource(resource,{request,retrievalInclude});
    if (ok) assert.equal(run(),resource);
    else assert.throws(run,/historical tool result/);
  }
});

test('screenshot sources bind answers and interrupted results', async () => {
  const {response} = actions();
  const retrievalInclude = ['computer_call_output.output.image_url'];
  const call = {type:'computer_call',id:'screen',call_id:'old',status:'completed'};
  const ref = {type:'item_reference',id:'o'}, shot = {type:'computer_screenshot'};
  const hidden = {type:'computer_call_output',id:'o',call_id:'old',output:shot,status:'completed'};
  const visible = {...hidden,output:{...shot,image_url:'AQ=='}};
  const request = {input:[call,ref],text:{format:{type:'json_object'}}};
  const options = {request,retrievalInclude,toolHistory:{referenced_items:[hidden]}};
  const message = {type:'message',role:'assistant',status:'completed',content:[{type:'output_text',text:'{}'}]};
  assert.equal(responseStructuredText(response(visible,message),options),'{}');
  for (const source of [{},{image_url:'AB=='},{image_url:'https://u@host/'},
                        {file_id:'x',image_url:'AQ=='},{file_id:'a/b'},{image_url:null}]) {
    const result = {...hidden,output:{...shot,...source}};
    assert.throws(() => responseStructuredText(response(result,message),options),ResponseStreamProtocolError);
    if (Object.keys(source).length) assert.throws(() => readResponseResource(response(result)),ResponseStreamProtocolError);
  }
  assert.ok(readResponseResource(response(hidden)));
  assert.ok(readResponseResource(response(visible)));
  for (const original of [hidden,{...visible,output:{...shot,image_url:'AB=='}}]) {
    assert.throws(() => readResponseResource(response(hidden),{request:{input:[call,original]}}),
                  ResponseStreamProtocolError);
  }
  const file = {...hidden,output:{...shot,file_id:'file1'}};
  for (const status of ['failed','incomplete','cancelled']) {
    const value = {...response(file),status}, opts = {request:{input:[call,file]}};
    assert.equal(readResponseResource(value,opts),value);
    const fragment = {type:'computer_call_output',status:'incomplete'};
    readResponseResource({...value,output:[fragment,{diagnostic:'stop'}]},opts);
    for (const output of [[hidden],[visible],[{...file,call_id:'foreign'}],
                          [{...file,output:{...shot,file_id:'file2'}}],[file,{...file,id:'o2'}],
                          [{...fragment,status:'completed'}]]) {
      const bad = {...value,output};
      assert.throws(() => readResponseResource(bad,opts),ResponseStreamProtocolError);
      if (status !== 'cancelled') {
        const cursor = new ResponseStreamCursor('resp',2);
        const event = {type:'response.'+status,response:bad,sequence_number:3};
        await assert.rejects(readResponseTerminal([event],{...opts,cursor}),ResponseStreamProtocolError);
        assert.deepEqual([cursor.sequence_number,cursor.terminal],[2,false]);
      }
    }
  }
});

test('screenshot confirmation uses the frozen call even without the old result', async () => {
  const {response} = actions();
  const check = {id:'A',code:'approve',message:'inspect'};
  const call = {type:'computer_call',id:'screen',call_id:'old',status:'completed',
                pending_safety_checks:[check,{id:'B'}]};
  const request = {input:[call,{type:'item_reference',id:'o'}]};
  const row = {type:'computer_call_output',id:'o',call_id:'old',status:'completed',
               output:{type:'computer_screenshot',file_id:'file1'}};
  for (const acks of [[],[check],[check,check],[{id:'B'},{...check,code:''}],[{id:'B',message:'new'},check]]) {
    const value = response({...row,acknowledged_safety_checks:acks});
    assert.throws(() => readResponseResource(value,{request}),/Unconfirmed/);
  }
  const good = response({...row,acknowledged_safety_checks:[{id:'B'},{id:'A',code:'approve'}]});
  async function* events() {
    check.code = 'changed';
    yield {type:'response.completed',response:good,sequence_number:3};
  }
  const cursor = new ResponseStreamCursor('resp',2);
  assert.equal(await readResponseTerminal(events(),{request,cursor}),good);
  assert.equal(cursor.terminal,true);
});

test('local shell reserves both aliases without reserving unrelated item IDs', () => {
  const { local, patch, request, response } = actions();
  const result = {type:'local_shell_call_output',id:'result',call_id:local.call_id,output:'ok'};
  const original = {...request,input:[local,result]};
  const fresh = {...local,id:'entry',call_id:'next'};
  for (const change of [{id:local.id}, {id:local.call_id}, {call_id:local.id}, {call_id:local.call_id}]) {
    const next = {...fresh,...change};
    assert.throws(() => readResponseResource(response(next), {request:original}), ResponseStreamProtocolError);
    assert.throws(() => readResponseResource(response(local,next), {request}), ResponseStreamProtocolError);
  }
  const legacy = {...request,input:[{type:result.type,id:local.id,output:'ok'}]};
  assert.throws(() => readResponseResource(response({...fresh,call_id:local.id}), {request:legacy}), /local shell/);
  for (const item of [fresh,{...fresh,id:fresh.call_id},{...fresh,call_id:result.id},{...patch,call_id:local.id}]) {
    const value = response(item);
    assert.equal(readResponseResource(value,{request:original}),value);
  }
});

test('mixed direct actions share request limits and unique identities', () => {
  const { patch, local, request, response } = actions();
  const result = response(patch, local);
  assert.equal(readResponseResource(result, { request }), result);
  for (const change of [{ parallel_tool_calls: false }, { tool_choice: { type: 'local_shell' } },
    { tool_choice: { type: 'allowed_tools', tools: [{ type: 'apply_patch' }] } },
    { tools: [{ type: 'apply_patch', allowed_callers: ['programmatic'] }] }]) {
    assert.throws(() => readResponseResource(result, { request: { ...request, ...change } }),
      ResponseStreamProtocolError);
  }
  for (const duplicate of [{ id: 'a' }, { call_id: 'pa' }]) {
    assert.throws(() => readResponseResource(response(patch, { ...local, ...duplicate }), { request }),
      ResponseStreamProtocolError);
  }
});

test('completed actions require valid payloads and incomplete output remains diagnostic', () => {
  const { patch, local, request, response } = actions();
  for (const change of [{ command: [] }, { command: [''] }, { command: ['x', '\0'] },
    { env: { x: 1 } }, { timeout_ms: true }, { user: 1 }, { extra: 'x' }]) {
    const item = { ...local, action: { ...local.action, ...change } };
    assert.throws(() => readResponseResource(response(item), { request }), ResponseStreamProtocolError);
  }
  for (const change of [{ path: '' }, { type: 'delete_file' }, { diff: null }, { path: '\ud800' }]) {
    const item = { ...patch, operation: { ...patch.operation, ...change } };
    assert.throws(() => readResponseResource(response(item), { request }), ResponseStreamProtocolError);
  }
  const failed = { ...response({ ...local, status: 'incomplete' }), status: 'incomplete' };
  assert.equal(readResponseResource(failed, { request }), failed);
});

test('program patch is published complete and only a live program may resume it', async () => {
  const { patch, response } = actions();
  const parent = { type: 'program', id: 'p', call_id: 'parent', fingerprint: 'seal', code: 'go()' };
  const child = { ...patch, caller: { type: 'program', caller_id: 'parent' } };
  const tools = [{ type: 'programmatic_tool_calling' }, { type: 'apply_patch', allowed_callers: ['programmatic'] }];
  const request = { tools, tool_choice: tools[0], parallel_tool_calls: false };
  const result = response(parent, child);
  const events = result.output.flatMap((item, output_index) => ['added', 'done'].map(
    phase => ({ type: 'response.output_item.' + phase, output_index, item })));
  events.push({ type: 'response.completed', response: result });
  assert.equal(await readResponseTerminal(events, { request }), result);
  const continued = { input: [parent], tools: [], tool_choice: 'none' };
  assert.deepEqual(readResponseResource(response(child), { request: continued }).output, [child]);
  continued.input.push({ type: 'program_output', call_id: 'parent', result: '', status: 'completed', id: 'end' });
  assert.throws(() => readResponseResource(response(child), { request: continued }), ResponseStreamProtocolError);
});

test('action permissions follow declaration order and allow a tool-only structured turn', () => {
  const { patch, request, response } = actions();
  request.text = { format: { type: 'json_object' } };
  request.tool_choice = 'required';
  assert.deepEqual(readResponseResource(response(patch), { request }).output, [patch]);
  request.input = [{ type: 'additional_tools', tools: [{ type: 'apply_patch', allowed_callers: ['programmatic'] }] }];
  assert.throws(() => readResponseResource(response(patch), { request }), ResponseStreamProtocolError);
  request.input.push({ type: 'additional_tools', tools: [{ type: 'apply_patch' }] });
  assert.deepEqual(readResponseResource(response(patch), { request }).output, [patch]);
});

test('computer action variant, selection and preview coordinates', () => {
  const {response} = actions();
  const click = {type:'click',x:9,y:4,button:'left'};
  const modern = {type:'computer'};
  const preview = {type:'computer_use_preview',display_width:10,display_height:5,environment:'browser'};
  const call = {type:'computer_call',id:'cu',call_id:'act',pending_safety_checks:[],status:'completed'};
  const batch = {...call,actions:[click,{type:'screenshot'}]}, single = {...call,action:click};
  for (const [tool,item] of [[modern,batch],[preview,single]]) {
    const request = {input:'lookup',tools:[tool],tool_choice:{type:tool.type}};
    const resource = response(item);
    assert.equal(readResponseResource(resource,{request}),resource);
    assert.deepEqual(responseClientCalls(resource,{request}),[]);
    for (const change of [{tool_choice:'none'},{tools:[]},{tools:[preview,modern]},
      {tools:[tool === modern ? preview : modern]}]) {
      assert.throws(() => readResponseResource(resource,{request:{...request,...change}}),ResponseStreamProtocolError);
    }
  }
  for (const action of [{...click,x:10},{...click,y:5},{...click,x:false},{...click,x:-1},
    {type:'drag',path:[{x:10,y:0}]},{type:'keypress',keys:[]},{type:'drag',path:[]},{type:'move',x:0.5,y:0}]) {
    assert.throws(() => readResponseResource(response({...call,action}),{
      request:{input:'lookup',tools:[preview]}}),ResponseStreamProtocolError);
  }
  for (const bad of [call,{...batch,actions:[]},{...batch,action:click},
    {...batch,pending_safety_checks:[{id:'p'},{id:'p'}]}]) {
    assert.throws(() => readResponseResource(response(bad),{
      request:{input:'lookup',tools:[modern]}}),ResponseStreamProtocolError);
  }
  const failed = {...response(call),status:'failed',error:{code:'server_error',message:'busy'}};
  assert.equal(readResponseResource(failed,{request:{input:'lookup',tools:[preview]}}),failed);
});

test('the computer echo binds the initial slot independently of a replacement', () => {
  const {response} = actions();
  const lookup = {type:'function',name:'lookup'};
  const tool = {type:'computer_use_preview',display_width:10,display_height:5,environment:'browser'};
  const tools = [lookup,tool];
  const action = {type:'computer_call',id:'cu',call_id:'act',pending_safety_checks:[],
    status:'completed',action:{type:'move',x:9,y:4}};
  const call = {type:'function_call',id:'f',call_id:'next',name:'lookup',arguments:'{}'};
  const request = {input:'lookup',tools};
  const value = response(action,call);
  assert.deepEqual(responseClientCalls(value,{request}),[call]);
  for (const echo of [[lookup],[tool,lookup],[lookup,{type:'computer'}],
    [lookup,{...tool,display_width:3}],[lookup,{...tool,environment:'linux'}]]) {
    assert.throws(() => responseClientCalls({...value,tools:echo},{request}),ResponseStreamProtocolError);
  }
  value.tools = tools;
  for (const id of ['cu','prior']) {
    const message = {type:'message',id,role:'user',status:'completed',content:[{type:'input_text',text:'lookup'}]};
    const original = {...request,input:[message]};
    const run = () => responseClientCalls(value,{request:original});
    if (id === 'cu') assert.throws(run,ResponseStreamProtocolError);
    else assert.deepEqual(run(),[call]);
  }
  const later = {type:'additional_tools',tools:[{...tool,display_width:20}]};
  const next = {request:{...request,input:[later]}};
  action.action.x = 19;
  assert.deepEqual(responseClientCalls(value,next),[call]);
  assert.throws(() => responseClientCalls({...value,tools:[lookup,...later.tools]},next),ResponseStreamProtocolError);
});

test('computer events freeze the batch and checks before recovery', async () => {
  const {response} = actions();
  const call = {type:'computer_call',id:'cu',call_id:'act',status:'completed',
    actions:[{type:'move',x:1,y:2},{type:'screenshot'}],pending_safety_checks:[{id:'p',message:'review'}]};
  const request = {input:'lookup',tools:[{type:'computer'}]};
  const start = {...call,status:'in_progress',actions:[],pending_safety_checks:[]};
  const events = [{type:'response.created',response:{id:'resp'},sequence_number:0},
    {type:'response.output_item.added',output_index:0,item:start,sequence_number:1},
    {type:'response.output_item.done',output_index:0,item:call,sequence_number:2}];
  for (const change of [{actions:[...call.actions].reverse()},{pending_safety_checks:[]},
    {pending_safety_checks:[{id:'p',message:'other'}]}]) {
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(events,{request,cursor,
      retrieveStored:async () => response({...call,...change})}),ResponseStreamProtocolError);
    assert.deepEqual([cursor.sequence_number,cursor.terminal],[0,false]);
    const final = {type:'response.completed',response:response(call),sequence_number:3};
    await readResponseTerminal([...events.slice(1),final],{request,cursor});
    assert.deepEqual([cursor.sequence_number,cursor.terminal],[3,true]);
    const changed = {...events[1],item:{...call,status:'in_progress',actions:[...call.actions].reverse()}};
    await assert.rejects(readResponseTerminal([events[0],changed,events[2],final],{request}),ResponseStreamProtocolError);
  }
});

test('local argv is frozen before lookup and a corrected replay keeps the cursor', async () => {
  const { local, request, response } = actions();
  const start = { ...local, status: 'in_progress', action: { type: 'exec', command: [], env: {} } };
  const events = [
    { type: 'response.created', response: { id: 'resp' }, sequence_number: 0 },
    { type: 'response.output_item.added', item: start, output_index: 0, sequence_number: 1 },
    { type: 'response.output_item.done', item: local, output_index: 0, sequence_number: 2 },
  ];
  const cursor = new ResponseStreamCursor();
  const retrieveStored = async () => {
    local.action.command[0] = 'changed';
    return response(local);
  };
  await assert.rejects(readResponseTerminal(events, { request, cursor, retrieveStored }), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 0);
  local.action.command[0] = 'read';
  events.push({ type: 'response.completed', response: response(local), sequence_number: 3 });
  await readResponseTerminal(events.slice(1), { request, cursor });
  assert.equal(cursor.sequence_number, 3);
});

function callFixture() {
  const request = { tools: [{ type: 'function', name: 'lookup' }] };
  const call = { type: 'function_call', id: 'fc_a', call_id: 'call_a', name: 'lookup',
    arguments: '{}', status: 'completed' };
  const response = { object: 'response', id: 'resp_a', status: 'completed', output: [call] };
  const events = [
    { type: 'response.created', response: { id: 'resp_a' } },
    { type: 'response.output_item.added', output_index: 0,
      item: { ...call, status: 'in_progress', arguments: '' } },
    { type: 'response.function_call_arguments.delta', item_id: 'fc_a', output_index: 0, delta: '{}' },
    { type: 'response.function_call_arguments.done', item_id: 'fc_a', output_index: 0, arguments: '{}' },
    { type: 'response.output_item.done', output_index: 0, item: { ...call } },
    { type: 'response.completed', response },
  ].map((event, sequence_number) => ({ ...event, sequence_number }));
  return { request, call, response, events };
}

test('bind original cache fields before dispatch and cursor commit', async () => {
  const {request, response, call, events} = callFixture();
  const fields = {prompt_cache_key:'𐀀'.repeat(512),prompt_cache_retention:'in-memory',
    prompt_cache_options:{mode:'explicit',ttl:'12h',comparison_response_id:'resp_p'}};
  const body = {...request,input:'Q',...fields};
  const usage = {input_tokens:1, output_tokens:1, total_tokens:2,
    input_tokens_details:{cached_tokens:0,cache_write_tokens:0},output_tokens_details:{reasoning_tokens:0}};
  const reply = {...response,usage,...fields,prompt_cache_retention:'in_memory'};
  assert.deepEqual(responseClientCalls(reply,{request:body}),[call]);
  for (const key of Object.keys(fields)) {
    const missing = {...reply};
    delete missing[key];
    assert.throws(() => responseClientCalls(missing,{request:body}),/cache/);
  }
  for (const change of [{prompt_cache_key:'private-cache'},{prompt_cache_retention:'24h'},
    {prompt_cache_options:{mode:'explicit',ttl:'12h'}},
    {prompt_cache_options:{...fields.prompt_cache_options,prewarm:false}}]) {
    const cursor = new ResponseStreamCursor();
    const frames = [...events.slice(0,-1),{...events.at(-1),response:{...reply,...change}}];
    await assert.rejects(readResponseTerminal(frames,{request:body,cursor}), error =>
      error instanceof ResponseStreamProtocolError && /cache/.test(error.message) &&
      !error.message.includes('private-cache'));
    // Pending tool events are private until the terminal is verified.
    assert.deepEqual([cursor.sequence_number,cursor.terminal],[0,false]);
    const recovered = [...events.slice(1,-1),{...events.at(-1),response:reply}];
    assert.equal(await readResponseTerminal(recovered,{request:body,cursor}),reply);
  }
});

test('output cannot hide requested fields by omitting the envelope', async () => {
  const {request:original, response, events} = callFixture();
  const fields = {user:'u',safety_identifier:'s',personality:'friendly',prompt_cache_key:'',
    prompt_cache_retention:'24h',prompt_cache_options:{mode:'explicit'}};
  const message = {type:'message',role:'assistant',content:[{type:'output_text',text:'A'}]};
  for (const [key,value] of Object.entries(fields)) {
    const request = {...original,input:'Q',[key]:value};
    const reason = key.startsWith('prompt_cache_') ? /cache/ : new RegExp(key);
    assert.throws(() => responseClientCalls(response,{request}),reason);
    assert.throws(() => readResponseResource({...response,output:[message]},{request}),reason);
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(events,{request,cursor}),reason);
    assert.deepEqual([cursor.response_id,cursor.sequence_number,cursor.terminal],[response.id,0,false]);
  }
});

test('cache defaults require a known original request', () => {
  const {request, response, call} = callFixture();
  const body = {...request,input:'Q'}, old = {...response,store:true};
  assert.deepEqual(responseClientCalls(old,{request:body}),[call]);
  const unexpected = {...old,prompt_cache_key:''};
  for (const fields of [{},{prompt_cache_key:null}]) {
    assert.throws(() => responseClientCalls(unexpected,{request:{...body,...fields}}),/cache/);
  }
  for (const fields of [{prompt_cache_retention:'24h'},{prompt_cache_options:{}}]) {
    assert.throws(() => responseClientCalls(old,{request:{...body,...fields}}),/cache/);
  }
  assert.deepEqual(responseClientCalls(unexpected,{request}),[call]);
  assert.deepEqual(responseClientCalls(unexpected,{request:{...body,prompt_cache_key:''}}),[call]);
});

test('prompt restricts actual dispatch without granting calls', () => {
  const { request, call, response } = callFixture();
  const body = { ...request, prompt: { id: 'pmpt_a', version: '1' } };
  const reply = { ...response, prompt: body.prompt };
  const other = { type: 'function', name: 'other' };
  const read = (changes, original = body) => responseClientCalls({ ...reply, ...changes }, { request: original });
  for (const tool_choice of ['none', other, { type: 'allowed_tools', mode: 'auto', tools: [other] }]) {
    assert.throws(() => read({ tool_choice }), ResponseStreamProtocolError);
  }
  const output = [call, { ...call, id: 'fc_b', call_id: 'call_b' }];
  for (const options of [{ parallel_tool_calls: false }, { tool_choice: body.tools[0] }]) {
    assert.throws(() => read({ output, ...options }), ResponseStreamProtocolError);
  }
  assert.deepEqual(read({ output, parallel_tool_calls: true }), output);
  assert.deepEqual(read({ tool_choice: 'none', output: [] }), []);
  assert.throws(() => read({ tool_choice: other, output: [] }), ResponseStreamProtocolError);
  const program = { type: 'program', id: 'p', call_id: 'run', code: 'run()', fingerprint: 'seal' };
  const child = { ...call, caller: { type: 'program', caller_id: 'run' } };
  assert.deepEqual(read({ output: [child], tool_choice: 'none' }, { ...body, input: [program] }), [child]);
});

test('prompt selector prefers global and rejects ambiguous bare names', () => {
  const { request, response, call } = callFixture();
  const prompt = { id: 'pmpt_a', version: '1' };
  const tool = request.tools[0];
  const group = { type: 'namespace', name: 'docs', tools: [tool] };
  const original = { input: 'Q', prompt, tools: [tool, group] };
  const reply = { ...response, prompt, tool_choice: tool };
  assert.deepEqual(responseClientCalls(reply, { request: original }), [call]);
  const nested = { ...call, namespace: 'docs' };
  reply.output = [nested];
  for (const tools of [[tool, group], [group, { ...group, name: 'also' }]]) {
    assert.throws(() => responseClientCalls(reply, { request: { ...original, tools } }), ResponseStreamProtocolError);
  }
  reply.tool_choice = { ...tool, name: 'docs.lookup' };
  assert.deepEqual(responseClientCalls(reply, { request: original }), [nested]);
  const hidden = { ...original, input: [{ type: 'item_reference', id: 'msg_prior' }] };
  assert.deepEqual(responseClientCalls(reply, { request: hidden }), [nested]);
});

test('prompt required accepts only possible prewarm or real work', () => {
  const { request, response } = callFixture();
  const body = { prompt: { id: 'pmpt_a', version: '1' } };
  const usage = { input_tokens: 2, output_tokens: 0, total_tokens: 2,
    input_tokens_details: { cached_tokens: 0 }, output_tokens_details: { reasoning_tokens: 0 } };
  const base = { ...response, prompt: body.prompt, output: [], usage };
  for (const tool_choice of ['required', request.tools[0]]) {
    const reply = { ...base, tool_choice };
    assert.equal(readResponseResource(reply, { request: body }), reply);
    assert.throws(() => readResponseResource(reply, { request: { ...body, prompt_cache_options: {} } }),
      ResponseStreamProtocolError);
    assert.throws(() => readResponseResource({ ...reply, usage: { ...usage, output_tokens: 1, total_tokens: 3 } },
      { request: body }), ResponseStreamProtocolError);
    const msg = { type: 'message', role: 'assistant', content: [{ type: 'refusal', refusal: 'No' }] };
    assert.deepEqual(responseClientCalls({ ...reply, output: [msg] }, { request: body }), []);
  }
  const { web } = hostedFixture();
  assert.deepEqual(responseClientCalls({ ...base, output: [web], tool_choice: 'required' }, { request: body }), []);
});

test('stored empty tool list must match the initial catalog', async () => {
  const { response } = callFixture();
  const reply = { ...response, output: [], store: true, background: false, metadata: {}, usage: usageFixture().usage,
    tool_choice: 'auto', parallel_tool_calls: true, max_tool_calls: null, created_at: 1 };
  let value;
  let gets = 0;
  const client = { responses: { retrieve: async () => { gets++; return value; } } };
  const get = body => retrieveStoredResponse(client, body, { responseId: reply.id });
  for (const body of [{ input: 'Q' }, { input: 'Q', tools: [] }]) {
    for (const bad of [reply, { ...reply, tools: null }, { ...reply, tools: [{ type: 'web_search' }] }]) {
      value = bad;
      await assert.rejects(get(body), ResponseStreamProtocolError);
    }
    value = { ...reply, tools: [] };
    assert.equal(await get(body), value);
  }
  gets = 0;
  await assert.rejects(get({ input: 'Q', tools: null }), ResponseStreamProtocolError);
  assert.equal(gets, 0);
});

test('prompt restricts charged work', () => {
  const { response } = hostedFixture();
  const request = { prompt: { id: 'pmpt_a', version: '1' } };
  Object.assign(response, { prompt: request.prompt });
  delete response.max_tool_calls;
  assert.equal(readResponseResource(response, { request }), response);
  assert.throws(() => readResponseResource({ ...response, max_tool_calls: 1 }, { request }), /budget/);
});

test('direct and program calls have distinct start conditions', async () => {
  const {request, events, response} = callFixture();
  const start = events[1].item;
  delete start.status;
  assert.equal(await readResponseTerminal(events, {request}), response);
  for (const status of ['completed', 'incomplete']) {
    start.status = status;
    await assert.rejects(readResponseTerminal(events, {request}), ResponseStreamProtocolError);
  }
  Object.assign(start, {status:'in_progress', arguments:'{'});
  events[2].delta = '}';
  await assert.rejects(readResponseTerminal(events, {request}), ResponseStreamProtocolError);
  const body = {input:[programFixture().program], tools:[{type:'programmatic_tool_calling'}]};
  for (const item of [start, events[4].item, response.output[0]]) {
    Object.assign(item, {caller:{type:'program', caller_id:'parent'}, status:'completed'});
  }
  for (const after of [null, 1]) {
    const cursor = new ResponseStreamCursor('resp_a', after);
    await assert.rejects(readResponseTerminal(after ? events.slice(2) : events,
      {cursor, request:body}), ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number, after ?? 0);
  }
  events.splice(2, 1);
  events.forEach((event, n) => { event.sequence_number = n; });
  start.arguments = '{}';
  assert.equal(await readResponseTerminal(events, {request:body}), response);
  start.arguments = '{';
  await assert.rejects(readResponseTerminal(events.slice(0, 2), {
    request:body, retrieveStored:async () => response,
  }), ResponseStreamProtocolError);
});

test('client tool ownership survives partial replay', async () => {
  const { request, response, events } = callFixture();
  const echo = {item_id:'fc_a', name:'lookup', call_id:'call_a', namespace:null, async:false, caller:{type:'direct'}};
  for (const slot of [1, 2, 3, 4]) {
    const frames = [...events];
    frames[slot] = {...events[slot], ...echo, vendor_extension:true};
    assert.equal(await readResponseTerminal(frames, {request}), response);
    for (const change of [{call_id:'different'}, {namespace:'other'}, {item_id:'other'},
      {caller:{type:'program', caller_id:'run'}}, {caller:{type:'direct', x:1}}, {agent:null},
      {async:true}, {async:0}, {async:null}, {async_:false},
      {agent:{agent_name:'root/other'}}, {action:'list_agents'}, {role:'assistant'}]) {
      frames[slot] = {...events[slot], ...change};
      for (const after of slot > 1 ? [null, 1] : [null]) {
        const cursor = new ResponseStreamCursor('resp_a', after);
        await assert.rejects(readResponseTerminal(after ? frames.slice(2) : frames,
          {request, cursor}), ResponseStreamProtocolError);
        assert.equal(cursor.terminal, false);
        assert.equal(cursor.sequence_number, after ?? 0);
      }
    }
  }
  for (const [key, value] of [['call_id','wrong'], ['namespace','other'], ['async',true]]) {
    const changed = [{...events[2], [key]:value}, {...events[3], [key]:echo[key]}];
    await assert.rejects(readResponseTerminal([...changed, ...events.slice(4)],
      {request, cursor:new ResponseStreamCursor('resp_a', 1)}), ResponseStreamProtocolError);
  }
  for (const item of [events[1].item, events[4].item, response.output[0], request.tools[0]]) item.async = true;
  events[2].async = true;
  assert.equal(await readResponseTerminal(events, {request}), response);
  const stored = {...response, output:[{...response.output[0], agent:{agent_name:'root/other'}}]};
  assert.throws(() => responseClientCalls(stored, {request}), ResponseStreamProtocolError);
  const item = {...response.output[0], model_extra:{agent:'extension'}};
  assert.deepEqual(responseClientCalls({...response, output:[item]}, {request}), [item]);
});

test('argument events bind each explicit name even on a suffix', async () => {
  const {request, events, response} = callFixture();
  for (const slot of [2, 3]) {
    for (const name of [null, '', false, ' lookup', 'search']) {
      const changed = events.slice();
      changed[slot] = {...events[slot], name};
      for (const after of [null, 1]) {
        const cursor = new ResponseStreamCursor('resp_a', after);
        await assert.rejects(readResponseTerminal(after ? changed.slice(2) : changed,
          {request, cursor}), ResponseStreamProtocolError);
        assert.deepEqual([cursor.terminal, cursor.sequence_number], [false, after ?? 0]);
      }
    }
    const valid = events.slice();
    valid[slot] = {...events[slot], name:'lookup'};
    assert.equal(await readResponseTerminal(valid, {request}), response);
  }
  const prefix = [{...events[2], name:'search'}, {...events[3], name:'lookup'}];
  await assert.rejects(readResponseTerminal([...prefix, ...events.slice(4)],
    {request, cursor:new ResponseStreamCursor('resp_a', 1)}), ResponseStreamProtocolError);
});

test('a projected refusal cannot vanish before dispatch', async () => {
  const { request, call, response, events } = callFixture();
  const part = {type:'refusal', refusal:'Declined'};
  const note = {type:'message', id:'m', role:'assistant', status:'completed', content:[part]};
  const event = {output_index:1, content_index:0, item_id:'m'};
  const terminal = {...events.at(-1), sequence_number:6};
  for (const bad of [{refusal:'Declined'}, {type:'output_text',text:'OK',refusal:'Declined'}]) {
    const row = {...event, type:'response.content_part.done', part:bad, sequence_number:5};
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal([...events.slice(0,-1), row, terminal], {
      request:{...request, stream:true}, cursor,
    }), /refusal part type/);
    assert.deepEqual([cursor.sequence_number, cursor.terminal], [0,false]);
  }
  for (const body of [undefined, {...request, stream:false}]) {
    for (const row of [{...event, type:'response.refusal.delta', delta:'D'},
      {...event, type:'response.refusal.done', refusal:'Declined'},
      {...event, type:'response.content_part.done', part},
      {type:'response.output_item.done', output_index:1, item:note},
      {type:'response.refusal.delta', delta:'D'}]) {
      const prefix = [...events.slice(0,-1), {...row, sequence_number:5}];
      for (const suffix of [[terminal], []]) {
        const cursor = new ResponseStreamCursor();
        await assert.rejects(readResponseTerminal([...prefix, ...suffix], {
          request:body, cursor, retrieveStored:async () => response,
        }), /projected refusal/i);
        assert.deepEqual([cursor.sequence_number, cursor.terminal], [0,false]);
      }
    }
    const agent = {agent_name:'child'};
    const valid = {...response, output:[call, {...note, agent}]};
    const row = {...event, type:'response.refusal.done', refusal:'Declined', sequence_number:5, agent};
    assert.equal(await readResponseTerminal([...events.slice(0,-1), row, {...terminal,response:valid}],
      {request:body}), valid);
  }
});

test('new actions cannot reuse visible call IDs, even across a gap or a local reference', async () => {
  const { request, call, response, events } = callFixture();
  const prior = {...call, id:'prior'};
  const result = {type:'function_call_output', id:'r', call_id:call.call_id, output:'done'};
  const patch = {type:'apply_patch_call_output', call_id:call.call_id, status:'completed'};
  const parent = {type:'program', caller_id:call.call_id};
  const owned = {...result, call_id:'other', caller:parent};
  const mcp = {type:'mcp_call', id:call.call_id, status:'completed'};
  for (const input of [[prior,result], [result,{type:'item_reference',id:'gap'}], [owned], [patch], [mcp],
    [{type:'mcp_approval_request', id:call.call_id}]]) {
    const original = {...request,input};
    assert.throws(() => responseClientCalls(response,{request:original}), /already in history/);
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(events, {cursor,request:original}), /already in history/);
    assert.equal(cursor.sequence_number,0);
    assert.equal(cursor.terminal,false);
  }
  const lookup = {...request,input:[{type:'item_reference',id:'r'}]};
  const options = {request:lookup, toolHistory:{referenced_items:[result]}};
  async function* mutate() {
    yield events[0];
    result.call_id = 'changed';
    yield* events.slice(1);
  }
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(mutate(), {...options,cursor}), /already in history/);
  await assert.rejects(readResponseTerminal(events.slice(1), {...options,cursor}), /settings changed/);
  assert.deepEqual(responseClientCalls(response,options),[call]);
  for (const change of [{id:'new'}, {caller:parent}, {approval_request_id:'a'}]) {
    const cursor = new ResponseStreamCursor();
    const original = {...request,input:[{...mcp,id:'prev'}]};
    await assert.rejects(readResponseTerminal(events.slice(0,1), {cursor,request:original}), /before a terminal/);
    const changed = {...original,input:[{...original.input[0],...change}]};
    await assert.rejects(readResponseTerminal(events.slice(1), {cursor,request:changed}), /settings changed/);
    assert.equal(cursor.sequence_number,0);
    assert.equal(await readResponseTerminal(events.slice(1), {cursor,request:original}),response);
  }
  assert.deepEqual(responseClientCalls(response,{request:{...request,input:[{...prior,call_id:'fresh'},
    {...result,call_id:'fresh'}]}}),[call]);
  const interrupted = {...response,status:'cancelled'};
  assert.deepEqual(responseClientCalls(interrupted,{request:{...request,input:[prior]}}),[]);
});

test('interrupted client tool ownership without item events', async () => {
  const {call, response, events} = callFixture();
  for (const type of ['function', 'custom']) {
    const request = {tools:[{type, name:'lookup'}]};
    const item = {...call, arguments:'{"p":', status:'incomplete'};
    if (type === 'custom') {
      item.type = 'custom_tool_call';
      item.input = item.arguments;
      delete item.arguments;
    }
    for (const status of ['failed', 'incomplete', 'cancelled']) {
      const good = {...response, status, output:[item]};
      assert.deepEqual(responseClientCalls(good, {request}), []);
      const read = (reply, cursor) => readResponseTerminal(status === 'cancelled' ? [] :
        [{...events.at(-1), type:'response.' + status, response:reply}],
        {request, cursor, retrieveStored:() => reply});
      for (const change of [{agent:{agent_name:'root/other'}}, {action:null}, {role:'assistant'}]) {
        const bad = {...good, output:[{...item, ...change}]};
        assert.throws(() => readResponseResource(bad, {request}), ResponseStreamProtocolError);
        const cursor = new ResponseStreamCursor('resp_a', 4);
        await assert.rejects(read(bad, cursor), ResponseStreamProtocolError);
        assert.deepEqual([cursor.terminal, cursor.sequence_number], [false, 4]);
      }
      const cursor = new ResponseStreamCursor('resp_a', 4);
      assert.equal(await read(good, cursor), good);
      assert.deepEqual([cursor.terminal, cursor.sequence_number], status === 'cancelled' ? [false, 4] : [true, 5]);
    }
  }
});

test('a later failure cannot rewrite an observed call', async () => {
  const { request, call, response, events } = callFixture();
  const frames = events.slice(0, -1);
  for (const status of ['failed', 'incomplete']) {
    const final = { ...response, status };
    const end = { ...events.at(-1), type: 'response.' + status, response: final };
    for (const output of [[], [{ ...call, call_id: 'different' }], [{ ...call, name: 'other' }],
      [{ ...call, arguments: '{"different":1}' }], [{ ...call, status: 'incomplete' }],
      [{ ...call, namespace: 'other' }]]) {
      const saved = { ...final, output };
      for (const lookup of [true, false]) {
        const cursor = new ResponseStreamCursor();
        const wrong = lookup ? frames : [...frames, { ...end, response: saved }];
        await assert.rejects(readResponseTerminal(wrong, { request, cursor,
          retrieveStored: () => lookup ? saved : assert.fail('unexpected GET') }), ResponseStreamProtocolError);
        assert.equal(cursor.terminal, false);
        assert.equal(cursor.sequence_number, 0);
        const result = await readResponseTerminal([...frames.slice(1), end], { request, cursor });
        assert.deepEqual(responseClientCalls(result, { request }), []);
        assert.ok(cursor.terminal);
      }
    }
    assert.deepEqual(responseClientCalls({ ...final, output: [] }, { request }), []);
  }
});

test('partial calls need no arguments.done or parseable payload', async () => {
  const { request, call, response, events } = callFixture();
  const prefix = [...events.slice(0, 2), { ...events[2], delta: '{"path":' }];
  const partial = { ...call, arguments: '{"path":', status: 'incomplete' };
  for (const status of ['failed', 'incomplete']) {
    const saved = { ...response, status, output: [partial] };
    const frames = [...prefix];
    if (status === 'incomplete') frames.push({ ...events[4], sequence_number: 3, item: partial });
    const end = { type: 'response.' + status, sequence_number: frames.length, response: saved };
    assert.equal(await readResponseTerminal([...frames, end], { request }), saved);
    assert.deepEqual(responseClientCalls(saved, { request }), []);
    for (const change of [{ delta: '{"other":' }, { item_id: 'foreign' }, { name: 'other' }]) {
      const bad = [...frames, end];
      bad[2] = { ...bad[2], ...change };
      await assert.rejects(readResponseTerminal(bad, { request }), ResponseStreamProtocolError);
    }
    const more = { ...partial, arguments: '{"path":"docs/' };
    const later = { ...saved, output: [more] };
    assert.equal(await readResponseTerminal(prefix, { request, retrieveStored: () => later }), later);
    if (status === 'incomplete') {
      const cursor = new ResponseStreamCursor();
      await assert.rejects(readResponseTerminal([...prefix, {...end, sequence_number:prefix.length}],
        {request, cursor}), ResponseStreamProtocolError);
      assert.deepEqual([cursor.sequence_number, cursor.terminal], [0, false]);
      assert.throws(() => readResponseResource({...saved, output:[{...partial, status:'in_progress'}]},
        {request}), ResponseStreamProtocolError);
      await assert.rejects(readResponseTerminal([...prefix, { ...frames.at(-1), item: more },
        { ...end, response: later }], { request }), ResponseStreamProtocolError);
    }
  }
});

test('only projected custom items can omit truncated status', async () => {
  const { events, response } = callFixture();
  for (const [type, field, tag, tool] of [['function_call', 'arguments', 'function_call_arguments', 'function'],
    ['custom_tool_call', 'input', 'custom_tool_call_input', 'custom']]) {
    const request = { stream: true, tools: [{ type: tool, name: 'lookup' }] };
    const call = { type, id: 'fc_a', call_id: 'call_a', name: 'lookup', [field]: 'raw' };
    const frames = [events[0], { ...events[1], item: { ...call, [field]: '' } },
      { ...events[2], type: 'response.' + tag + '.delta', delta: 'raw' },
      { ...events[4], item: call, sequence_number: 3 }];
    const saved = { ...response, status: 'incomplete', output: [call] };
    const end = { type: 'response.incomplete', sequence_number: 4, response: saved };
    if (tool === 'custom') assert.equal(await readResponseTerminal([...frames, end], { request }), saved);
    else await assert.rejects(readResponseTerminal([...frames, end], { request }), ResponseStreamProtocolError);
    for (const status of ['completed', 'incomplete', null]) {
      const changed = { ...end, response: { ...saved, output: [{ ...call, status }] } };
      await assert.rejects(readResponseTerminal([...frames, changed], { request }), ResponseStreamProtocolError);
    }
  }
});

test('cancelled call binds partial arguments without dispatch', async () => {
  const { request, call, response, events } = callFixture();
  for (const [type, key, tag, tool] of [['function_call', 'arguments', 'function_call_arguments', 'function'],
    ['custom_tool_call', 'input', 'custom_tool_call_input', 'custom']]) {
    const item = {type, id: 'fc_a', call_id: 'call_a', name: 'lookup', status: 'in_progress'};
    const prefix = [events[0], {...events[1], item: {...item, [key]: ''}},
      {...events[2], type: 'response.' + tag + '.delta', delta: '{"a":'}];
    item[key] = '{"a":1';
    const saved = {...response, status: 'cancelled', output: [item]};
    const body = {stream: true, tools: [{type: tool, name: 'lookup'}]};
    assert.equal(await readResponseTerminal(prefix, {request: body, retrieveStored: () => saved}), saved);
    assert.deepEqual(responseClientCalls(saved, {request: body}), []);
    for (const output of [[], [{...item, call_id: 'c'}], [{...item, name: 'other'}],
      [{...item, [key]: '{"b":1'}], [{...item, id: 'fc_b'}]]) {
      await assert.rejects(readResponseTerminal(prefix, {request: body, retrieveStored: () => ({...saved, output})}),
        ResponseStreamProtocolError);
    }
  }
  const saved = {...response, status: 'cancelled'};
  const opts = {request, retrieveStored: () => saved};
  assert.equal(await readResponseTerminal(events.slice(0, -1), opts), saved);
  call.arguments = '{"more":1}';
  await assert.rejects(readResponseTerminal(events.slice(0, -1), opts), ResponseStreamProtocolError);
});

test('resume cannot change tools even if the new receipt agrees', async () => {
  const { request, response, events } = callFixture();
  Object.assign(request, { tool_choice: { type: 'function', name: 'lookup' },
    parallel_tool_calls: false, max_tool_calls: 1 });
  Object.assign(request.tools[0], { parameters: { type: 'object', properties: {} }, strict: true });
  const original = structuredClone(request);
  const cursor = new ResponseStreamCursor();
  async function* interrupt() {
    request.tools[0].strict = false;
    yield events[0];
  }
  await assert.rejects(readResponseTerminal(interrupt(), { cursor, request }), /before a terminal/);
  for (const modified of [request, { ...original, tool_choice: 'auto' }, { ...original, max_tool_calls: 2 },
    { ...original, parallel_tool_calls: true }, {}, undefined]) {
    await assert.rejects(readResponseTerminal(events.slice(1), { cursor, request: modified,
      retrieveStored: () => assert.fail('unexpected lookup') }), /tool settings changed/);
    assert.equal(cursor.sequence_number, 0);
  }
  response.tool_choice = 'auto';
  await assert.rejects(readResponseTerminal(events.slice(1), { cursor, request: original }), /tool choice/);
  assert.equal(cursor.sequence_number, 0);
  response.tool_choice = { name: 'lookup', type: 'function' };
  assert.equal(await readResponseTerminal(events.slice(1), { cursor, request: original }), response);
  assert.equal(cursor.sequence_number, 5);
});

test('tool choice preserves native projections and supplied fields', () => {
  const { response } = callFixture();
  Object.assign(response, { status: 'incomplete', output: [] });
  for (const type of ['local_shell', 'web_search', 'web_search_2025_08_26']) {
    const choice = { type };
    const expected = { type: 'allowed_tools', mode: 'required', tools: [choice] };
    const request = { tool_choice: choice };
    response.tool_choice = expected;
    assert.equal(readResponseResource(response, { request }), response);
    for (const bad of [choice, { ...expected, mode: 'auto' }, { ...expected, tools: [choice, choice] },
      { ...expected, tools: [{ ...choice, name: null }] }]) {
      assert.throws(() => readResponseResource({ ...response, tool_choice: bad }, { request }), /tool choice/);
    }
  }
  for (const type of ['web_search_preview', 'web_search_preview_2025_03_11']) {
    response.tool_choice = { type };
    assert.equal(readResponseResource(response, { request: { tool_choice: { type } } }), response);
  }
});

test('native limits are checked before progress and dispatch', async () => {
  const { request, response, events } = callFixture();
  Object.assign(request, { parallel_tool_calls: false, max_tool_calls: 1 });
  for (const patch of [{ max_tool_calls: true }, { parallel_tool_calls: 0 },
    { max_tool_calls: null }, { parallel_tool_calls: true }]) {
    const value = { ...response, created_at: 1, ...request, ...patch };
    assert.throws(() => responseClientCalls(value, { request }), /tool limits/);
    const cursor = new ResponseStreamCursor();
    Object.assign(value, { output: [], status: 'in_progress' });
    await assert.rejects(readResponseTerminal([{ ...events[0], response: value }], { cursor, request }), /tool limits/);
    assert.equal(cursor.sequence_number, null);
  }
});

test('compaction keeps known tools and replacements in order', async () => {
  const { request, response, call, events } = callFixture();
  const seal = { type: 'compaction', id: 's', encrypted_content: 'sealed' };
  const strict = { ...request.tools[0], strict: true, parameters: {
    type: 'object', required: ['path'], properties: { path: { type: 'string' } } } };
  const add = { type: 'additional_tools', id: 'a', role: 'developer', tools: [strict] };
  const next = { ...add, id: 'b', tools: request.tools };
  for (const input of [[add, seal], [next, add, seal], [next, seal, add]]) {
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(events, { request: { input }, cursor }), /differ from declaration/);
    assert.equal(cursor.sequence_number, 0);
  }
  for (const input of [[add, next, seal], [add, seal, next], [seal]])
    assert.deepEqual(responseClientCalls(response, { request: { input } }), [call]);
  assert.throws(() => responseClientCalls(response, { request: { input: [{ role: 'user', content: 'q' }, seal] } }),
    ResponseStreamProtocolError);
});

test('bind references and sealed prefix before lookup', async () => {
  const { request, response, call, events } = callFixture();
  const strict = { ...request.tools[0], strict: true, parameters: {
    type: 'object', required: ['path'], properties: { path: { type: 'string' } } } };
  const add = { type: 'additional_tools', id: 'a', role: 'developer', tools: [strict] };
  const seal = { type: 'compaction', id: 's', encrypted_content: 'sealed' };
  for (const ref of [{ id: 'a' }, { id: 'a', type: null }, { id: 'a', type: 'item_reference' }]) {
    const original = { input: [ref, seal] }, saved = structuredClone(original);
    const toolHistory = { referenced_items: [structuredClone(add)] };
    async function* partial() {
      toolHistory.referenced_items[0].tools[0].parameters.required.length = 0;
      yield events[0];
    }
    await assert.rejects(readResponseTerminal(partial(), { request: original, toolHistory,
      retrieveStored: () => response }), /differ from declaration/);
    assert.deepEqual(original, saved);
  }
  for (const record of [seal, { ...seal, type: 'reasoning', summary: [] }]) {
    const options = { request: { input: [record] },
      toolHistory: { sealed_prefix: { encrypted_content: 'sealed', items: [add] } } };
    assert.throws(() => responseClientCalls(response, options), /differ from declaration/);
    call.arguments = '{"path":"docs/MODEL.md"}';
    assert.deepEqual(responseClientCalls(response, options), [call]);
    call.arguments = '{}';
  }
});

test('local history must bind exactly before lookup', async () => {
  const { events } = callFixture();
  const ref = { type: 'item_reference', id: 'a' };
  const item = { type: 'message', id: 'a', role: 'user', status: 'completed',
    content: [{ type: 'input_text', text: 'hello' }] };
  const seal = { type: 'compaction', id: 's', encrypted_content: 'sealed' };
  const references = (...referenced_items) => ({ referenced_items });
  const sealed = (items = [item], encrypted_content = 'sealed') => ({ sealed_prefix: { items, encrypted_content } });
  for (const [input, toolHistory] of [
    [[ref], {}], [[ref], references()], [[ref], references(ref)], [[ref], references({ ...item, id: 'b' })],
    [[ref, ref], references(item)], [[ref], references(item, item)], [[ref, item], references(item)],
    [[ref], { referenced_items: Array(4097).fill(item) }], [[{ ...ref, tools: [] }], references(item)],
    [[seal], sealed([item], 'other')], [[seal], sealed([ref])], [[item, seal], sealed()],
    [[item], sealed()], [[seal], sealed(Array(4096).fill(item))]
  ]) {
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(events, { request: { input }, cursor, toolHistory,
      retrieveStored: () => assert.fail('lookup') }), /local tool history/);
    assert.equal(cursor.response_id, null);
  }
});

test('tool item metadata must be replayable', () => {
  const { response, call } = callFixture();
  const boundary = '项'.repeat(85) + 'a';
  const valid = { ...call, id: boundary, caller: { type: 'direct' } };
  delete valid.status;
  assert.deepEqual(responseClientCalls({ ...response, output: [valid] }), [valid]);
  for (const patch of [{ id: boundary + 'b' }, { status: null }, { caller: { type: 'direct', caller_id: null } },
    { caller: { type: 'direct', extra: true } }]) {
    assert.throws(() => responseClientCalls({ ...response, output: [{ ...call, ...patch }] }),
      ResponseStreamProtocolError);
  }
});

test('the output item ID is distinct from the call ID and unique across output', () => {
  const { response, call } = callFixture();
  for (const order of [0, 1]) {
    const output = [call];
    output.splice(order, 0, { type: 'message', role: 'assistant', id: call.call_id, status: 'completed',
      content: [{ type: 'output_text', text: 'ok', annotations: [] }] });
    assert.deepEqual(responseClientCalls({ ...response, output }), [call]);
    output[order].id = call.id;
    assert.throws(() => responseClientCalls({ ...response, output }), ResponseStreamProtocolError);
  }
});

test('an oversized argument item ID does not trigger a lookup', async () => {
  for (const index of [2, 3]) {
    const { events, request, response } = callFixture();
    events[index].item_id = '项'.repeat(86);
    let seen = 0;
    await assert.rejects(readResponseTerminal(events.slice(0, index + 1), { request, retrieveStored() {
      seen++; return response;
    } }), ResponseStreamProtocolError);
    assert.equal(seen, 0);
  }
});

test('tool payloads and identities must round-trip before dispatch', () => {
  const { response } = callFixture();
  for (const [type, payload, unexpected] of [
    ['function_call', { arguments: '{}' }, 'input'], ['custom_tool_call', { input: '原文' }, 'arguments'],
  ]) {
    const call = { type, id: 'item', call_id: '索'.repeat(85) + 'a',
      name: '查询', namespace: '文档', status: 'completed', ...payload };
    const item = patch => ({ ...response, output: [{ ...call, ...patch }] });
    assert.deepEqual(responseClientCalls(item({})), [call]);
    for (const patch of [{ [unexpected]: null }, { [unexpected]: 'other' },
      { call_id: '索'.repeat(85) + 'ab' }, { name: 'lookup<tool>' }, { name: 'a'.repeat(257) },
      { namespace: 'doc\x7f' }, { namespace: '\n' }, { async: null }, { async: false, async_: true }]) {
      assert.throws(() => responseClientCalls(item(patch)), ResponseStreamProtocolError);
    }
  }
});

test('mixed payload is rejected at added, done, terminal and recovery', async () => {
  for (const at of [1, 4, 5]) {
    const { events, request, response } = callFixture();
    const item = at === 5 ? events[at].response.output[0] : events[at].item;
    item.input = 'conflicting';
    let seen = 0;
    await assert.rejects(readResponseTerminal(events, { request, retrieveStored() {
      seen++; return response;
    } }), ResponseStreamProtocolError);
    assert.equal(seen, 0);
  }
  const { events, request, response, call } = callFixture();
  await assert.rejects(readResponseTerminal(events.slice(0, -1), {
    request, retrieveStored: () => ({ ...response, output: [{ ...call, input: null }] }),
  }), ResponseStreamProtocolError);
});

test('executable arguments must be an unambiguous object even without a request', () => {
  const { request, call, response } = callFixture();
  for (const text of ['', '[{}]', 'null', '{"x":NaN}', '{"x":1e1000001}', '{"x":"\\ud800"}',
    '{"x":{"t":1,"\\u0074":2}}', '{"x":' + '['.repeat(64) + ']'.repeat(64) + '}',
    '{"x":[' + '0,'.repeat(65534) + '0]}', '{"x":1}{}']) {
    call.arguments = text;
    assert.throws(() => readResponseResource(response), /arguments JSON/);
    const diagnostic = { ...response, status: 'incomplete' };
    assert.equal(readResponseResource(diagnostic, { request }), diagnostic);
  }
  call.arguments = '{"__proto__":{},"constructor":true,"b":[null,1e1000000]}';
  assert.equal(readResponseResource(response), response);
  response.output = [{ type: 'custom_tool_call', id: 't', call_id: 'c', name: 'text', input: 'raw text' }];
  assert.equal(readResponseResource(response), response);
});

test('format failure does not release a call or advance a cursor', async () => {
  const { request, call, response, events } = callFixture();
  const parameters = { type: 'object', required: ['at'], properties: { at: { type: 'string', format: 'date' } } };
  Object.assign(request.tools[0], { strict: true, parameters });
  const raw = '{"at":"1900-02-29"}';
  call.arguments = events[2].delta = events[3].arguments = events[4].item.arguments = raw;
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(events, { request, cursor }), /differ from declaration/);
  assert.equal(cursor.sequence_number, 0);
  assert.throws(() => responseClientCalls(response, { request }), ResponseStreamProtocolError);
  request.tools[0].strict = false;
  assert.deepEqual(responseClientCalls(response, { request }), [call]);
});

test('format and literal apply through references', () => {
  const check = value => {
    const { schema, response, request } = structuredFixture(JSON.stringify({ n: value }));
    const rule = { type: 'string', format: 'hostname', pattern: '^docs\\.test$' };
    schema.properties.n = { anyOf: [{ type: 'null' }, rule] };
    return () => readResponseResource(response, { request });
  };
  for (const value of [null, 'docs.test']) check(value)();
  for (const value of ['docsXtest', 'other.test']) assert.throws(check(value), ResponseStreamProtocolError);
  for (const [format, value] of [['hostname', 'xn--0-ymc5o'], ['duration', 'P' + '9'.repeat(65536)]]) {
    const { schema, response, request } = structuredFixture(JSON.stringify({ n: value }));
    schema.properties.n = { type: 'string', format };
    assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
  }
});

test('nested parameters use exact decimal values, typed equality and local references', () => {
  const { request, call, response } = callFixture();
  const leaf = { type: 'number', minimum: -2, exclusiveMaximum: 3, multipleOf: 0.25 };
  const schema = { $defs: { 'a/b': leaf }, type: 'object', required: ['rows', 'info'],
    additionalProperties: false, properties: {
      rows: { type: 'array', minItems: 2, maxItems: 2, items: { anyOf: [
        { $ref: '#/%24defs/a~1b' }, { type: 'string', minLength: 1, maxLength: 1 }] } },
      info: { enum: [{ id: 1, flags: [null, true] }] } } };
  Object.assign(request.tools[0], { parameters: schema, strict: true });
  const valid = '{"rows":[-1.25,"🔎"],"info":{"flags":[null,true],"id":1.0}}';
  for (const n of ['-1.25', '-2', '0.250e+1', '-0', '2.75']) {
    call.arguments = valid.replace('-1.25', n);
    assert.equal(readResponseResource(response, { request }), response);
  }
  for (const text of [...['-2.25', '3', '0.25000000000000001', 'true'].map(n => valid.replace('-1.25', n)),
    valid.replace('🔎', 'ab'), valid.replace('-1.25,', ''), valid.replace('true', '1'),
    valid.replace('1.0', '1.00000000000000001'), valid.replace('rows', 'other'),
    valid.slice(0, -1) + ',"__proto__":{}}']) {
    call.arguments = text;
    assert.throws(() => readResponseResource(response, { request }), /differ from declaration/);
  }
});

test('advisory direct arguments follow active constraints', async () => {
  const { request, response, call, events } = callFixture();
  const fn = { ...request.tools[0], strict: false, parameters: { type: 'object',
    properties: { path: { type: 'string' } }, required: ['path'] } };
  Object.assign(request, { input: 'read', tools: [fn] });
  assert.deepEqual(responseClientCalls(response, { request }), [call]);
  for (const settings of [{ tool_choice: 'required' }, { parallel_tool_calls: false },
    { tool_choice: { type: 'function', name: 'lookup' } }, { text: { format: { type: 'json_object' } } },
    { tools: [fn, { type: 'custom', name: 'other' }] }]) {
    const options = { request: { ...request, ...settings } };
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(events, { ...options, cursor }), /differ from declaration/);
    assert.equal(cursor.sequence_number, 0);
    assert.equal(cursor.terminal, false);
    assert.throws(() => responseClientCalls(response, options), /differ from declaration/);
  }
  call.arguments = '{"path":"docs/STATUS.md","extra":1}';
  assert.deepEqual(responseClientCalls(response, { request: { ...request, tool_choice: 'required' } }), [call]);
});

test('budget cannot relax other calls in the same step', async () => {
  const { response, call } = callFixture();
  const fn = { type: 'function', name: 'lookup', strict: false, parameters: { required: ['path'] } };
  const client = { type: 'tool_search_call', id: 's', execution: 'client', status: 'completed',
    call_id: 'find', arguments: {} };
  const server = { ...client, execution: 'server', call_id: null, arguments: { paths: ['lookup'] } };
  const result = { type: 'tool_search_output', id: 'r', execution: 'server', status: 'completed',
    call_id: null, tools: [] };
  const first = { ...call, id: 'first', call_id: 'one', arguments: '{"path":"docs"}' };
  const file = { type: 'file_search_call', id: 'fs', status: 'completed', queries: ['q'], results: null };
  const program = { type: 'program', id: 'p', call_id: 'run', code: 'text(42)', fingerprint: 'seal' };
  const end = { type: 'program_output', id: 'done', call_id: 'run', result: '42', status: 'completed' };
  const forTool = tool => ({ input: 'read', tools: [fn, tool], max_tool_calls: 1 });
  const vm = { type: 'programmatic_tool_calling' };
  for (const [tool, output] of [
    [{ type: 'tool_search', execution: 'client' }, [client, call]],
    [{ type: 'tool_search', execution: 'server' }, [server, call, result]],
    [{ type: 'file_search', vector_store_ids: ['vs_docs'] }, [first, file, call]],
    [vm, [program, call, end]],
  ]) {
    const request = forTool(tool), resource = { ...response, output };
    const cursor = new ResponseStreamCursor(resource.id, 5);
    assert.throws(() => responseClientCalls(resource, { request }), /differ from declaration/);
    await assert.rejects(readResponseTerminal([
      { type: 'response.completed', response: resource, sequence_number: 6 },
    ], { request, cursor }), /differ from declaration/);
    assert.deepEqual([cursor.sequence_number, cursor.terminal], [5, false]);
  }
  const resource = { ...response, output: [program, end, first, call] };
  assert.deepEqual(responseClientCalls(resource, { request: forTool(vm) }), [first, call]);
});

test('file search can relax only after observed completion', async () => {
  const { response, call, events } = callFixture();
  const fn = { type: 'function', name: 'lookup', strict: false, parameters: { required: ['path'] } };
  const request = { input: 'read', tools: [fn, { type: 'file_search', vector_store_ids: ['vs_docs'] }],
    max_tool_calls: 1 };
  const item = { type: 'file_search_call', id: 'fs', status: 'completed', queries: ['q'], results: null };
  response.output.unshift(item);
  const begin = { type: 'response.output_item.added', output_index: 0,
    item: { ...item, status: 'in_progress', queries: [] } };
  const end = { type: 'response.output_item.done', output_index: 0, item };
  const phases = ['in_progress', 'searching', 'completed'].map(phase => ({
    type: 'response.file_search_call.' + phase, output_index: 0, item_id: 'fs' }));
  const parts = events.slice(1, -1).map(e => ({ ...e, output_index: 1 }));
  for (const overlap of [true, false]) {
    const frames = [events[0], begin, ...phases, end, ...parts.slice(2), events.at(-1)];
    frames.splice(overlap ? 3 : 6, 0, ...parts.slice(0, 2));
    frames.forEach((e, i) => { e.sequence_number = i; });
    if (overlap) {
      for (const flow of [frames, frames.slice(0, 5)]) {
        const cursor = new ResponseStreamCursor();
        await assert.rejects(readResponseTerminal(flow, { request, cursor, retrieveStored: () => response }),
          /differ from declaration/);
        assert.deepEqual([cursor.sequence_number, cursor.terminal], [0, false]);
      }
      for (const after of [4, 5, 6]) {
        const cursor = new ResponseStreamCursor(response.id, after);
        await assert.rejects(readResponseTerminal(frames.slice(after + 1), { request, cursor }),
          /differ from declaration/);
        assert.deepEqual([cursor.sequence_number, cursor.terminal], [after, false]);
      }
    } else assert.equal(await readResponseTerminal(frames, { request }), response);
  }
  assert.deepEqual(responseClientCalls(response, { request }), [call]);
});

test('trusted prefix limits calls before claim or stream commit', async () => {
  for (const key of ['previous_response_id', 'conversation']) {
    const { request, response, call, events } = callFixture();
    const tool = { ...request.tools[0], defer_loading: true };
    response[key] = key === 'conversation' ? { id: 'old' } : 'old';
    const body = { input: 'read', tools: [tool, { type: 'tool_search' }], [key]: 'old' };
    const inherited = { [key]: 'old', items: [] };
    const options = { request: body, toolHistory: { inherited } };
    assert.deepEqual(responseClientCalls(response, { request: body }), [call]);
    assert.throws(() => responseClientCalls(response, options), /Tool call conflicts/);
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(events, { ...options, cursor }), /Tool call conflicts/);
    assert.deepEqual([cursor.sequence_number, cursor.terminal], [0, false]);
    const raw = { type: 'custom_tool_call', name: 'raw', id: 'ct_a', call_id: 'raw_a',
      status: 'completed', input: 'read' };
    const custom = { ...response, output: [raw] };
    assert.throws(() => responseClientCalls(custom, options), /Tool call conflicts/);
    inherited.items.push({ type: 'additional_tools', role: 'developer',
      tools: [request.tools[0], { type: 'custom', name: 'raw' }] });
    assert.deepEqual(responseClientCalls(response, options), [call]);
    assert.deepEqual(responseClientCalls(custom, options), [raw]);
    delete body.input;
    assert.deepEqual(responseClientCalls(response, options), [call]);
    body.input = undefined;
    assert.deepEqual(responseClientCalls(response, options), [call]);
    body.input = null;
    assert.throws(() => responseClientCalls(response, options), /local tool history/);
  }
});

test('inherited options only tighten known function parameters', () => {
  const { response, call } = callFixture();
  const fn = { type: 'function', name: 'lookup', strict: false, parameters: { required: ['path'] } };
  const prompt = { id: 'pmpt_a', version: '1' };
  const request = { prompt, input: [{ type: 'additional_tools', role: 'developer', tools: [fn] },
    { role: 'user', content: 'read' }] };
  response.prompt = prompt;
  assert.deepEqual(responseClientCalls({ ...response, tool_choice: 'auto' }, { request }), [call]);
  for (const settings of [{ tool_choice: 'required' }, { parallel_tool_calls: false },
    { text: { format: { type: 'json_object' } } }, { tool_choice: { type: 'function', name: 'lookup' } }]) {
    assert.throws(() => responseClientCalls({ ...response, ...settings }, { request }), /differ from declaration/);
  }
  assert.deepEqual(responseClientCalls({ ...response, parallel_tool_calls: false, tools: [fn] },
    { request: { prompt, input: 'read' } }), [call]);
});

test('implicit object keywords and wire references', () => {
  const { response, call } = callFixture();
  const fn = { type: 'function', name: 'lookup', strict: false, parameters: { required: ['path'] } };
  const shared = { type: 'integer', enum: Array.from({ length: 501 }, (_, i) => i) };
  const obj = { type: 'object' }, union = { anyOf: [{ type: 'string' }] };
  const defs = { X: union, '00': { type: 'string' } };
  for (const [strict, params] of [
    [false, { properties: { left: shared, right: shared } }],
    [false, { $ref: '#/default', default: obj, $defs: { X: obj } }],
    ...[{ additionalProperties: true }, { required: ['x', 'x'] }, { required: [1] }]
      .map(extra => [false, { properties: { q: { ...union, ...extra } } }]),
    [true, { properties: { q: { ...union, additionalProperties: false, required: ['x'] } } }],
    ...[[true, 'X/anyOf/0'], [false, 'X/anyOf/00'], [true, '00']].map(([ok, path]) =>
      [ok, { properties: { q: { $ref: '#/$defs/' + path } }, $defs: defs }]),
    [true, { description: undefined, properties: { q: { type: 'string', title: undefined } } }],
    [false, { description: null, properties: { q: { type: 'string' } } }],
  ]) {
    const own = { type: 'function', name: 'lookup', parameters: { type: 'object', ...params } };
    for (const tools of [[own], [fn, { ...own, name: 'other' }]]) {
      const request = { input: 'read', tools };
      if (strict) assert.throws(() => responseClientCalls(response, { request }), /differ from declaration/);
      else assert.deepEqual(responseClientCalls(response, { request }), [call]);
    }
  }
});

test('generation fallback preserves only submitted requirements', () => {
  const { request, response, call } = callFixture();
  const schema = { type: 'object', properties: { q: { type: 'array' } } };
  request.tools[0].parameters = schema;
  request.input = 'read';
  request.tool_choice = 'required';
  assert.deepEqual(responseClientCalls(response, { request }), [call]);
  assert.ok(!Object.hasOwn(schema, 'required'));
  schema.required = ['q'];
  assert.throws(() => responseClientCalls(response, { request }), /differ from declaration/);
});

test('advisory peers and unknown history', () => {
  const { response, call } = callFixture();
  const fn = { type: 'function', name: 'lookup', strict: false, parameters: { required: ['path'] } };
  const other = { type: 'function', name: 'other' };
  for (const parameters of [{ $ref: '#' }, { type: 'object', properties: { q: { type: 'array' } } },
    { type: 'object', additionalProperties: true }]) {
    const request = { tools: [fn, { ...other, parameters }], input: 'read' };
    assert.deepEqual(responseClientCalls(response, { request }), [call]);
  }
  const request = { tools: [fn, other], input: 'read', previous_response_id: 'resp_previous' };
  response.previous_response_id = request.previous_response_id;
  assert.deepEqual(responseClientCalls(response, { request }), [call]);
  const toolHistory = { inherited: { previous_response_id: 'resp_previous', items: [] } };
  assert.throws(() => responseClientCalls(response, { request, toolHistory }), /differ from declaration/);
});

test('parameters are pinned before the first fragment', async () => {
  const { request, response, events } = callFixture();
  const schema = { type: 'object', required: ['path'], properties: { path: { const: 'safe' } } };
  Object.assign(request.tools[0], { parameters: schema, strict: true });
  const cursor = new ResponseStreamCursor();
  async function* stream() {
    schema.required.length = 0;
    yield* events;
  }
  await assert.rejects(readResponseTerminal(stream(), { request, cursor }), /differ from declaration/);
  assert.equal(cursor.sequence_number, 0);
  await assert.rejects(readResponseTerminal(events.slice(1), { request, cursor }), /tool settings changed/);
  assert.equal(cursor.sequence_number, 0);
  schema.required.push('path');
  const value = '{"path":"safe"}';
  events[2].delta = events[3].arguments = value;
  events[4].item.arguments = response.output[0].arguments = value;
  assert.equal(await readResponseTerminal(events.slice(1), { request, cursor }), response);
  assert.equal(cursor.sequence_number, 5);
});

test('implicit parameters and nested defaults leave the request unchanged', () => {
  const { request, call, response } = callFixture();
  const tool = request.tools[0];
  const check = () => responseClientCalls(response, { request });
  call.arguments = '{"extra":42}';
  for (const omitted of [{}, { strict: null, parameters: null }]) {
    request.tools = [{ ...tool, ...omitted }];
    assert.throws(check, /differ from declaration/);
  }
  const item = { type: 'object', properties: { path: { type: 'string' } } };
  tool.parameters = { type: 'object', properties: { files: { type: 'array', items: item } } };
  request.tools = [tool];
  const original = structuredClone(request);
  for (const args of ['{}', '{"files":[{}]}', '{"files":[{"path":"a","extra":42}]}']) {
    call.arguments = args;
    assert.throws(check, /differ from declaration/);
  }
  call.arguments = '{"files":[{"path":"a"}]}';
  assert.deepEqual(check(), [call]);
  assert.deepEqual(request, original);
  item.additionalProperties = true;
  call.arguments = '{}';
  assert.deepEqual(check(), [call]);
  Object.assign(tool, { strict: false, parameters: null });
  call.arguments = '{"extra":42}';
  assert.deepEqual(check(), [call]);
});

test('implicit fallback keeps the submitted fields', () => {
  const { request, call, response } = callFixture();
  const check = () => responseClientCalls(response, { request });
  for (const path of [{}, { $ref: '#/$defs/missing' }, { type: 'other' },
    { type: 'string', format: 'unrecognized' }, { type: 'string', unknown: 1 }]) {
    request.tools[0].parameters = { type: 'object', properties: { path } };
    assert.deepEqual(check(), [call]);
  }
  request.tools[0].parameters = { type: 'object', properties: { path: { type: 'string' } },
    required: ['path'], unknown: 1 };
  assert.throws(check, /differ from declaration/);
});

test('default required fields are checked before advancing the cursor', async () => {
  const { request, events } = callFixture();
  request.tools[0].parameters = { type: 'object', properties: { path: { type: 'string' } } };
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(events, { request, cursor }), /differ from declaration/);
  assert.equal(cursor.sequence_number, 0);
});

test('additional tools replace the live schema and recursion must advance', () => {
  const { request, call, response } = callFixture();
  const schema = { type: 'object', properties: { n: { type: ['integer', 'null'] }, child: { $ref: '#' } },
    required: ['n'] };
  const tool = { ...request.tools[0], parameters: schema };
  request.input = [{ type: 'additional_tools', tools: [tool] }];
  call.arguments = '{"n":null,"child":{"n":20e-1}}';
  assert.throws(() => readResponseResource(response, { request }), /differ from declaration/);
  schema.properties.child = { anyOf: [{ $ref: '#' }, { type: 'null' }] };
  call.arguments = '{"n":null,"child":{"n":20e-1,"child":null}}';
  assert.equal(readResponseResource(response, { request }), response);
  call.arguments = '{"n":null,"child":{"n":2.00000000000000001,"child":null}}';
  assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
  tool.parameters = { $ref: '#' };
  assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
  request.input.push({ type: 'additional_tools', tools: [{ ...tool, strict: false }] });
  assert.equal(readResponseResource(response, { request }), response);
});

function structuredFixture(...texts) {
  const schema = { type: 'object', required: ['n'], properties: { n: { type: 'number' } },
    additionalProperties: false };
  const request = { text: { format: { type: 'json_schema', name: 'amount',
    schema: { $defs: { 'a/b~': schema }, $ref: '#/%24defs/a~1b~0' } } } };
  const content = texts.map(text => ({ type: 'output_text', text }));
  const message = { type: 'message', role: 'assistant', status: 'completed', content };
  const response = { object: 'response', id: 'resp_x', status: 'completed', output: [message] };
  return { request, schema, response };
}

test('submitted format fields preserve types, nulls and ordered arrays', () => {
  const { response, request } = structuredFixture('{"n":3}');
  response.text = { ...structuredClone(request.text), verbosity: 'high' };
  assert.equal(responseStructuredText(response, { request }), '{"n":3}');
  Object.assign(request.text.format, { strict: null, description: 'amount in cents' });
  assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
  response.text = structuredClone(request.text);
  readResponseResource(response, { request });
  for (const strict of [false, NaN, Infinity]) {
    response.text.format.strict = strict;
    assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
  }
  response.text.format.strict = null;
  response.text.format.schema.$defs['a/b~'].additionalProperties = 0;
  assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
});

test('tool dispatch, refusal and unfinished turns still check submitted text options', () => {
  const tool = promptFrames().at(-1).response;
  const request = { prompt: tool.prompt, text: { format: { type: 'json_object' } } };
  const resource = { ...tool, text: structuredClone(request.text) };
  assert.deepEqual(responseClientCalls(resource, { request }), tool.output);
  assert.throws(() => responseClientCalls(tool, { request }), ResponseStreamProtocolError);
  const { response } = structuredFixture();
  response.output[0].content.push({ type: 'refusal', refusal: 'no' });
  response.text = { format: { type: 'text' }, verbosity: 'low' };
  readResponseResource(response, { request: { text: { verbosity: 'low' } } });
  for (const text of [{ verbosity: 'high' }, request.text]) {
    assert.throws(() => readResponseResource(response, { request: { text } }), ResponseStreamProtocolError);
  }
  for (const status of ['failed', 'incomplete', 'cancelled']) {
    assert.throws(() => readResponseResource({ ...response, status }, { request: { text: request.text } }),
      ResponseStreamProtocolError);
  }
});

test('live resume cannot replace or omit the original format after a bad terminal', async () => {
  const { request, response } = structuredFixture('{"n":3}');
  const original = structuredClone(request);
  const cursor = new ResponseStreamCursor();
  const final = { type: 'response.completed', sequence_number: 1, response };
  async function* changed() {
    yield { type: 'response.created', sequence_number: 0,
      response: { id: response.id, text: structuredClone(original.text) } };
    request.text.format.name = 'edited';
    response.text = request.text;
    yield final;
  }
  await assert.rejects(readResponseTerminal(changed(), { cursor, request }), /format differs/);
  assert.equal(cursor.sequence_number, 0);
  for (const options of [request, undefined]) {
    await assert.rejects(readResponseTerminal([final], { cursor, request: options }), /changed on resume/);
  }
  response.text = original.text;
  assert.equal(await readResponseTerminal([final], { cursor, request: original }), response);
  assert.equal(cursor.sequence_number, 1);
});

test('structured Responses require a complete object with the requested root keys', () => {
  const { response, request } = structuredFixture('{"n":', '9007199254740993}');
  assert.equal(readResponseResource(response, { request }), response);
  for (const text of ['[]', 'null', '{}', '{"n":1, "extra":2}', '{"n":', '{"n":1} true',
    '{"n":{"x":1,"\\u0078":2}}', '{"n":"\\uD800"}', '{"n":NaN}',
    '{"n":' + '9'.repeat(16385) + '}', '{"n":[' + '0,'.repeat(65533) + '0]}',
    '{"n":' + '['.repeat(64) + '0' + ']'.repeat(64) + '}', '{"n":1}' + ' '.repeat(1024 * 1024)]) {
    assert.throws(() => readResponseResource(structuredFixture(text).response, { request }),
      { name: 'ResponseStreamProtocolError', response_id: 'resp_x' });
  }
  readResponseResource(structuredFixture('{"n":1e400}').response, { request });
  for (const change of [{ output_text: '{}' }, { text: { format: { type: 'text' } } },
    { output: [] }, { output: response.output.concat(response.output) }]) {
    assert.throws(() => readResponseResource({ ...response, ...change }, { request }), ResponseStreamProtocolError);
  }
});

test('structured parent preserves text and checks all speakers', () => {
  const answer = '{"n":9007199254740993}';
  const { request, response } = structuredFixture(answer.slice(0, 5), answer.slice(5));
  const child = { ...structuredFixture('🔍').response.output[0], agent: { agent_name: 'reader' } };
  response.output.unshift(child);
  response.output_text = '🔍' + answer;
  assert.equal(readResponseResource(response, { request }), response);
  assert.equal(responseStructuredText(response, { request }), answer);
  for (const output_text of [answer, '🔍', answer + '🔍', '🔍' + answer + ' ', 1]) {
    assert.throws(() => readResponseResource({ ...response, output_text }, { request }), ResponseStreamProtocolError);
  }
  for (const agent of [{}, { agent_name: '' }, { agent_name: 1 }, null]) {
    const output = [{ ...child, agent }, response.output[1]];
    assert.throws(() => responseStructuredText({ ...response, output }, { request }), ResponseStreamProtocolError);
  }
  assert.throws(() => responseStructuredText(response, {}), /format required/);
  assert.throws(() => responseStructuredText({ ...response, q4t_audio: {} }, { request }), /speech/);
});

test('stored JSON checks supplied output_text before the SDK can replace it', async () => {
  const { response } = structuredFixture('🔍', 'hello');
  const request = {input:'Q', background:true};
  const { id:responseId } = response;
  const base = {...response, store:true, metadata:{}, background:true};
  for (const status of ['completed','incomplete','failed','cancelled']) {
    const decoded = {...base, status, output_text:'🔍hello'};
    let calls = 0;
    const read = output_text => retrieveStoredResponse({responses:{retrieve:id => {
      assert.equal(id, responseId);
      ++calls;
      return compactRequest(decoded, JSON.stringify({...decoded, output_text}));
    }}}, request, {responseId});
    for (const value of [undefined, null, '🔍hello']) assert.equal(await read(value), decoded);
    for (const value of ['', '🔍', 'hello🔍', '🔍hello ', 0, false, {}, []]) {
      await assert.rejects(read(value), error => error instanceof ResponseStreamProtocolError &&
        error.response_id === responseId && error.message === 'Invalid output_text projection');
    }
    assert.equal(calls, 11);
  }
});

test('projection includes only visible message text even on truncation', () => {
  const { response } = structuredFixture('🔍', 'hello');
  response.output[0].content.push({ type: 'refusal', refusal: 'hidden' });
  response.output.unshift({ type: 'reasoning', content: [{ type: 'output_text', text: 'private' }] });
  for (const status of ['completed', 'incomplete', 'failed', 'cancelled']) {
    const raw = { ...response, status, output_text: '🔍hello' };
    assert.equal(readResponseResource(raw), raw);
    for (const output_text of ['🔍', 'private🔍hello', '🔍hellohidden', 7]) {
      assert.throws(() => readResponseResource({ ...raw, output_text }), /output_text projection/);
    }
  }
});

test('structured phase selects only the final parent answer and refusal', () => {
  const { response, request } = structuredFixture('{"n":7}');
  const parent = { ...response.output[0], id: 'last', phase: 'final_answer' };
  const note = { ...structuredFixture('{"n":0}').response.output[0], id: 'note', phase: 'commentary' };
  const child = { ...parent, agent: { agent_name: 'reader' }, id: 'child' };
  for (const last of [parent, { ...parent, phase: null }, response.output[0]]) {
    const answer = { ...response, output: [note, child, last], output_text: '{"n":0}{"n":7}{"n":7}' };
    assert.equal(responseStructuredText(answer, { request }), '{"n":7}');
  }
  for (const output of [[note], [note, child], [parent, note], [parent, parent]]) {
    assert.throws(() => responseStructuredText({ ...response, output }, { request }), ResponseStreamProtocolError);
  }
  const required = { tool_choice: 'required', tools: [{ type: 'function', name: 'read' }] };
  const refusal = { ...parent, content: [{ type: 'refusal', refusal: 'Declined' }] };
  const interim = { ...response, output: [{ ...refusal, phase: 'commentary' }] };
  assert.throws(() => readResponseResource(interim, { request: required }), /Required direct/);
  assert.equal(responseStructuredText({ ...response, output: [note, refusal] },
    { request: { ...request, ...required } }), null);
  for (const phase of ['unknown', false, {}, 0]) {
    assert.throws(() => readResponseResource({ ...response, output: [{ ...parent, phase }] }), /phase/);
  }
});

test('structured answer respects prior root refusal without skipping validation', () => {
  const { response, request } = structuredFixture('{"n":7}');
  const final = { ...response.output[0], phase: 'final_answer', id: 'last' };
  const refused = { type: 'refusal', refusal: 'Declined' };
  const note = { ...final, phase: 'commentary', id: 'note', content: [refused] };
  const progress = { ...final, phase: 'commentary', id: 'progress' };
  for (const body of [request, { text: { format: { type: 'json_object' } } }]) {
    for (const owner of [{}, { agent: { agent_name: 'root' } }, { agent: { agent_name: 'reader' } }]) {
      for (const content of [[refused], [{ ...refused, refusal: '' }], [...progress.content, refused]]) {
        const output = [{ ...note, ...owner, content }, progress, final];
        const reply = { ...response, output };
        const saved = structuredClone(reply);
        assert.equal(readResponseResource(reply, { request: body }), reply);
        const expected = owner.agent?.agent_name === 'reader' ? '{"n":7}' : null;
        assert.equal(responseStructuredText(reply, { request: body }), expected);
        assert.deepEqual(reply, saved);
        assert.deepEqual(responseClientCalls(reply, { request: body }), []);
      }
    }
  }
  const bad = { ...final, content: [{ type: 'output_text', text: '{"n":false}' }] };
  for (const tail of [[bad], [final, final], [final, progress]]) {
    assert.throws(() => responseStructuredText({ ...response, output: [note, ...tail] }, { request }),
      ResponseStreamProtocolError);
  }
});

test('plain handoff checks final answers but keeps tool preambles', () => {
  const { response } = structuredFixture('Checking');
  const note = { ...response.output[0], id:'m' };
  const final = { ...note, phase:'final_answer' };
  const refusal = { ...note, content:[{type:'refusal', refusal:'Declined'}] };
  const { call } = callFixture();
  const slow = { ...call, async:true };
  const view = (...output) => ({object:'response', id:'resp_x', status:'completed', output});
  for (const last of [final, refusal, {...refusal,phase:null}, {...refusal,agent:{agent_name:'root'}}]) {
    for (const bad of [view(call,last), view(last,call), view(last,slow)]) {
      for (const read of [readResponseResource, responseClientCalls]) {
        assert.throws(() => read(bad), /conflicts with client action/);
      }
    }
    assert.deepEqual(responseClientCalls(view(slow,last)), [slow]);
  }
  for (const bad of [{...refusal,phase:'commentary'}, {...refusal,content:[{type:'refusal',refusal:''}]},
    {...refusal,content:[...note.content,...refusal.content]}]) {
    assert.throws(() => responseClientCalls(view(slow,bad)), /Invalid refusal/);
  }
  for (const preamble of [note, {...note,phase:null}, {...note,phase:'commentary'},
    {...refusal,agent:{agent_name:'root/reader'}}]) {
    assert.deepEqual(responseClientCalls(view(preamble,call)), [call]);
  }
  assert.deepEqual(responseClientCalls(view(refusal)), []);
});

test('structured handoff keeps only independent answers after all-async calls', () => {
  const { response, request } = structuredFixture('{"n":7}');
  const answer = { ...response.output[0], id:'final', phase:'final_answer' };
  const root = { ...answer, agent:{agent_name:'root'} };
  const child = { ...answer, id:'child', agent:{agent_name:'root/reader'} };
  const { call } = callFixture();
  const background = { ...call, id:'async', call_id:'slow', name:'extra', async:true };
  request.tools = [{type:'function', name:'lookup'}, {type:'function', name:'extra', async:true}];
  const opts = {request};
  const view = (...output) => ({...response, output, text:request.text});
  for (const last of [answer, root, { ...answer, phase:null }, response.output[0],
    { ...answer, content:[{type:'refusal', refusal:'Declined'}] }]) {
    for (const bad of [view(last,call), view(call,last), view(background,call,last),
      view(last,background), view(call,background,last)]) {
      for (const read of [responseStructuredText, readResponseResource, responseClientCalls]) {
        assert.throws(() => read(bad, opts), /conflicts with client action/);
      }
      assert.throws(() => responseClientCalls(bad), /conflicts with client action/);
    }
  }
  for (const parent of [answer, root]) {
    const independent = view(child, background, parent);
    assert.equal(responseStructuredText(independent, opts), '{"n":7}');
    assert.deepEqual(responseClientCalls(independent, opts), [background]);
  }
  const note = { ...answer, phase:'commentary' };
  assert.equal(responseStructuredText(view(child,note,call), opts), null);
  assert.deepEqual(responseClientCalls(view(child,note,call), opts), [call]);
  assert.deepEqual(responseClientCalls(view(background,call), opts), [background,call]);
  assert.throws(() => responseClientCalls(view({...call,async:true},answer), opts),
    ResponseStreamProtocolError);
});

test('message phase survives projected lookup without a request', async () => {
  const { response } = structuredFixture('{"n":7}');
  const item = { ...response.output[0], id: 'msg', phase: 'commentary' };
  const event = { type: 'response.output_item.done', output_index: 0, sequence_number: 3, item };
  const cursor = new ResponseStreamCursor('resp_x', 2);
  for (const patch of [{ phase: 'final_answer' }, { phase: null }, { id: 'other' },
    { agent: { agent_name: 'reader' } }]) {
    const changed = { ...response, output: [{ ...item, ...patch }] };
    await assert.rejects(readResponseTerminal([event], { cursor, retrieveStored: () => changed }), /phase/);
    assert.equal(cursor.sequence_number, 2);
    assert.equal(cursor.terminal, false);
  }
  const final = { ...response, output: [item] };
  assert.equal(await readResponseTerminal([event], { cursor, retrieveStored: () => final }), final);
  assert.equal(cursor.sequence_number, 2);
  for (const phase of ['final_answer', 'unknown']) {
    const changed = { ...event, item: { ...item, phase }, sequence_number: 4 };
    await assert.rejects(readResponseTerminal([event, changed], { cursor }), /phase/);
    assert.equal(cursor.sequence_number, 2);
  }
});

test('projected phase requires a consistent speaker', async () => {
  const { response } = structuredFixture('{"n":7}');
  const item = { ...response.output[0], id: 'msg', phase: 'final_answer' };
  const agent = { agent_name: 'reader' };
  const child = { ...item, agent };
  const event = { type: 'response.output_item.done', output_index: 0, sequence_number: 3, item };
  for (const request of [undefined, { text: { format: { type: 'json_object' } } }]) {
    const delta = { type: 'response.output_text.delta', agent, item_id: 'msg',
      output_index: 0, sequence_number: 3, delta: '7' };
    for (const source of [{ ...event, agent }, delta, { ...event, item: child, agent: { agent_name: 'other' } }]) {
      const cursor = new ResponseStreamCursor('resp_x', 2);
      await assert.rejects(readResponseTerminal([source], { cursor, request,
        retrieveStored: () => ({ ...response, output: [source.item ?? item] }) }), /agent|owner/);
      assert.equal(cursor.sequence_number, 2);
      assert.equal(cursor.terminal, false);
    }
  }
  for (const source of [{ ...event, item: child }, { ...event, item: child, agent }]) {
    const saved = { ...response, output: [child] };
    assert.equal(await readResponseTerminal([source], { cursor: new ResponseStreamCursor('resp_x', 2),
      retrieveStored: () => saved }), saved);
  }
});

test('projected phase cannot reuse a message identity', async () => {
  const { response, request } = structuredFixture('{"n":7}');
  const item = { ...response.output[0], id: 'msg', phase: 'commentary' };
  const saved = { ...response, output: [item, { ...item, phase: 'final_answer' }] };
  assert.throws(() => responseStructuredText(saved, { request }), /Duplicate output item ID/);
  const cursor = new ResponseStreamCursor('resp_x', 2);
  const event = { type: 'response.output_item.done', output_index: 0, sequence_number: 3, item };
  await assert.rejects(readResponseTerminal([event], { cursor, retrieveStored: () => saved }),
    /Duplicate output item ID/);
  assert.equal(cursor.sequence_number, 2);
  assert.equal(cursor.terminal, false);
  for (const row of saved.output) delete row.id;
  assert.equal(responseStructuredText(saved, { request }), '{"n":7}');
});

test('projected phase obeys the output limit', () => {
  const { response, request } = structuredFixture('{"n":7}');
  const final = { ...response.output[0], id: 'last', phase: 'final_answer' };
  const rows = Array.from({ length: 512 }, (_, i) => ({ ...final, id: String(i), phase: 'commentary' }));
  assert.equal(responseStructuredText({ ...response, output: [...rows.slice(1), final] }, { request }), '{"n":7}');
  assert.throws(() => responseStructuredText({ ...response, output: [...rows, final] }, { request }), /output limit/);
});

test('projected phase rejects malformed message IDs', () => {
  const { response, request } = structuredFixture('{"n":7}');
  for (const id of [null, 7, true, {}, [], '', '汉'.repeat(342), '\ud800']) {
    const output = ['commentary', 'final_answer'].map(phase => ({ ...response.output[0], id, phase }));
    assert.throws(() => responseStructuredText({ ...response, output }, { request }), /message ID/);
  }
});

test('visible response times have numeric types', () => {
  const { response } = structuredFixture('{}');
  for (const value of ['1', true, {}, [], Infinity, NaN]) {
    for (const key of ['created_at', 'completed_at']) {
      assert.throws(() => readResponseResource({ ...response, [key]: value }), /timestamp/);
    }
  }
  assert.throws(() => readResponseResource({ ...response, created_at: null }), /timestamp/);
  const usage = { input_tokens: 1, output_tokens: 2, total_tokens: 3,
    input_tokens_details: { cached_tokens: 0 }, output_tokens_details: { reasoning_tokens: 0 } };
  for (const completed_at of [null, 1, 1.5]) {
    const item = { ...response, completed_at, created_at: 0.5, usage };
    assert.equal(readResponseResource(item), item);
  }
});

test('only the parent can answer or refuse', () => {
  const { request, response } = structuredFixture('{"n":7}');
  const agent = { agent_name: 'reader' };
  response.output[0].agent = agent;
  assert.throws(() => readResponseResource(response, { request }), /Missing or ambiguous/);
  const parent = structuredFixture('{"n":"7"}').response.output[0];
  response.output.push(parent);
  assert.throws(() => responseStructuredText(response, { request }), /fields differ/);
  parent.content = [{ type: 'refusal', refusal: 'Declined' }];
  assert.equal(responseStructuredText({ ...response, output_text: '{"n":7}' }, { request }), null);
  response.output = [{ ...parent, agent }];
  assert.throws(() => readResponseResource(response, { request }), /Missing or ambiguous/);
  const required = { tool_choice: 'required', tools: [{ type: 'function', name: 'read' }] };
  assert.throws(() => readResponseResource(response, { request: required }), /Required direct/);
  response.output.push(parent);
  assert.equal(readResponseResource(response, { request: required }), response);
});

test('structured values follow nested declarations without rounding', () => {
  const { request, response, schema } = structuredFixture('{"n":[{"revision":', '7.66e2}]}');
  const leaf = { type: 'object', required: ['revision'], additionalProperties: false,
    properties: { revision: { type: 'integer', minimum: 1, maximum: 766 } } };
  schema.properties.n = { type: 'array', minItems: 1, items: leaf };
  assert.equal(readResponseResource(response, { request }), response);
  for (const value of ['[{}]', '[{"revision":"766"}]', '[{"revision":true}]', '[]',
    '[{"revision":766.00000000000000001}]', '[{"revision":765.99999999999999999}]',
    '[{"revision":766,"extra":1}]', '[{"revision":767}]']) {
    const item = structuredFixture('{"n":' + value + '}').response;
    assert.throws(() => readResponseResource(item, { request }), /fields differ/);
    assert.equal(readResponseResource(item, { request: { text: { format: { type: 'json_object' } } } }), item);
  }
});

test('response schema is frozen across same-ID retrieval', async () => {
  const { request, response, schema } = structuredFixture('{"n":3.00000000000000001}');
  const leaf = schema.properties.n;
  leaf.const = 3;
  const cursor = new ResponseStreamCursor('resp_x', 5);
  await assert.rejects(readResponseTerminal([], { request, cursor, retrieveStored(id) {
    assert.equal(id, 'resp_x');
    delete leaf.const;
    return response;
  } }), /fields differ/);
  assert.equal(cursor.sequence_number, 5);
  leaf.const = 3;
  const final = structuredFixture('{"n":3.00}').response;
  const event = { type: 'response.completed', sequence_number: 6, response: final };
  assert.equal(await readResponseTerminal([event], { cursor, request }), final);
  assert.equal(cursor.sequence_number, 6);
});

test('non-answer turns, diagnostic text and plain responses keep their own contracts', async () => {
  const { response, request } = structuredFixture('partial');
  for (const status of ['failed', 'incomplete', 'cancelled']) {
    readResponseResource({ ...response, status }, { request });
    assert.equal(responseStructuredText({ ...response, status }, { request }), null);
  }
  readResponseResource(response, { request: { text: { format: { type: 'text' } } } });
  response.output[0].content = [{ type: 'refusal', refusal: 'Declined' }];
  readResponseResource(response, { request });
  response.output[0].content.push({ type: 'output_text', text: '{}' });
  assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
  readResponseResource({ ...response, output: [] }, { request: { ...request, prompt_cache_options: { prewarm: true } } });
  const tool = callFixture();
  tool.request.text = { format: { type: 'json_object' } };
  assert.equal(await readResponseTerminal(tool.events, { request: tool.request }), tool.response);
  assert.equal(responseStructuredText(tool.response, { request: tool.request }), null);
  assert.throws(() => readResponseResource({ ...tool.response, output_text: '{}' }, { request: tool.request }),
    ResponseStreamProtocolError);
});

test('structured request is frozen before reading and a rejected terminal stays replayable', async () => {
  const { request, schema, response } = structuredFixture('{}');
  const cursor = new ResponseStreamCursor('resp_x', 5);
  await assert.rejects(readResponseTerminal([], { cursor, request, retrieveStored: async () => response }),
    ResponseStreamProtocolError);
  async function* events() {
    schema.required.length = 0;
    yield { type: 'response.completed', response, sequence_number: 6 };
  }
  await assert.rejects(readResponseTerminal(events(), { cursor, request }), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 5);
  schema.required.push('n');
  response.output[0].content[0].text = '{"n":1}';
  assert.equal(await readResponseTerminal(events(), { cursor, request }), response);
  assert.equal(cursor.sequence_number, 6);
});

test('conversation stays pinned across asynchronous retrieval and a corrected replay', async () => {
  const request = { model: 'org/alias', conversation: { id: 'original' } };
  const response = { object: 'response', id: 'r', status: 'completed', model: 'org/alias',
    output: [], conversation: { id: 'swapped' } };
  const cursor = new ResponseStreamCursor();
  async function* events() {
    request.conversation.id = 'swapped';
    yield { type: 'response.created', response: { id: 'r' }, sequence_number: 0 };
  }
  await assert.rejects(readResponseTerminal(events(), { request, cursor, retrieveStored(id) {
    assert.equal(id, 'r');
    return response;
  } }), error => error instanceof ResponseStreamProtocolError && error.response_id === 'r');
  assert.equal(cursor.sequence_number, 0);
  request.conversation.id = response.conversation.id = 'original';
  const final = { type: 'response.completed', response, sequence_number: 1 };
  assert.equal(await readResponseTerminal([final], { request, cursor }), response);
  assert.equal(cursor.sequence_number, 1);
});

test('terminal context mismatch cannot commit a cursor', async () => {
  const request = { model: 'alias', input: 'q' };
  const valid = { object: 'response', id: 'r', status: 'completed', model: 'alias', output: [] };
  for (const patch of [{ model: null }, { model: 'other' }, { previous_response_id: 'other' },
    { conversation: {} }, { conversation: { id: 'other' } }]) {
    const cursor = new ResponseStreamCursor('r', 1);
    const event = { type: 'response.completed', response: { ...valid, ...patch }, sequence_number: 2 };
    await assert.rejects(readResponseTerminal([event], { request, cursor }), ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number, 1);
  }
  for (const patch of [{ model: null }, { conversation: {} }, { previous_response_id: '' },
    { previous_response_id: 'prior', conversation: 'other' }]) {
    assert.throws(() => readResponseResource(valid, { request: { ...request, ...patch } }),
      ResponseStreamProtocolError);
  }
});

test('mismatched arguments or identity leave the complete call replayable', async () => {
  const { request, call, response, events } = callFixture();
  for (const [index, change] of [[2, { delta: '[]' }], [3, { name: 'other' }], [3, { output_index: 1 }],
    [2, { item_id: 'fc_b' }], [4, { item: { ...call, call_id: 'call_b' } }]]) {
    const modified = events.slice();
    modified[index] = { ...events[index], ...change };
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(modified, {
      request, cursor, retrieveStored() { assert.fail('unexpected retry'); }
    }), error => error instanceof ResponseStreamProtocolError && error.response_id === 'resp_a');
    assert.equal(cursor.sequence_number, 0);
    assert.equal(await readResponseTerminal(events.slice(1), { cursor, request }), response);
    assert.equal(cursor.sequence_number, 5);
  }
});

test('JSON and lookup reject duplicate tool call IDs', async () => {
  const { request, call, response, events } = callFixture();
  response.output.push({ ...call, id: 'fc_b' });
  assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
  await assert.rejects(readResponseTerminal(events.slice(0, 2), { request, retrieveStored: () => response }),
    ResponseStreamProtocolError);
});

test('a conflicting completion never commits or returns a call', async () => {
  const { response, request, events } = callFixture();
  for (const change of [{ error: {} }, { incomplete_details: { reason: 'max_output_tokens' } },
    { object: 'conversation' }, { object: null }]) {
    const item = { ...response, ...change };
    const changed = [...events.slice(0, -1), { ...events.at(-1), response: item }];
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(changed, { request, cursor }),
      error => error instanceof ResponseStreamProtocolError && error.response_id === 'resp_a');
    assert.equal(cursor.sequence_number, 0);
    assert.throws(() => readResponseResource(item), ResponseStreamProtocolError);
    await assert.rejects(readResponseTerminal(events.slice(0, 2), { request, retrieveStored: () => item }),
      ResponseStreamProtocolError);
    assert.equal(await readResponseTerminal(events.slice(1), { request, cursor }), response);
  }
  delete response.object;
  await assert.rejects(readResponseTerminal(events), /terminal response object/);
});

test('a saved suffix observes the parallel limit captured before iteration', async () => {
  const { call, response, events } = callFixture();
  response.output.push({ ...call, id: 'fc_b', call_id: 'call_b' });
  const request = { parallel_tool_calls: false };
  const cursor = new ResponseStreamCursor('resp_a', 4);
  async function* suffix() {
    request.parallel_tool_calls = true;
    yield events.at(-1);
  }
  await assert.rejects(readResponseTerminal(suffix(), { request, cursor }), /Multiple direct/);
  assert.equal(cursor.sequence_number, 4);
  assert.equal(await readResponseTerminal(suffix(), { request, cursor }), response);
  assert.equal(cursor.sequence_number, 5);
});

test('a named tool is single-use while a required subset allows multiple calls', () => {
  const { request, call, response } = callFixture();
  response.output.push({ ...call, id: 'fc_b', call_id: 'call_b' });
  const named = { ...request, tool_choice: request.tools[0], parallel_tool_calls: true };
  const subset = { ...request, tool_choice: { type: 'allowed_tools', mode: 'required', tools: request.tools } };
  assert.throws(() => readResponseResource(response, { request: named }), /Multiple direct/);
  assert.equal(readResponseResource(response, { request: subset }), response);
  response.output = [];
  for (const options of [named, subset]) {
    assert.throws(() => readResponseResource(response, { request: options }), /Required direct/);
  }
});

test('required preserves refusals, prewarm and unsuccessful results', () => {
  const { request, response } = callFixture();
  request.tool_choice = 'required';
  const part = { type: 'refusal', refusal: 'Cannot complete this request.' };
  const message = { type: 'message', role: 'assistant', content: [part] };
  const refused = { ...response, output: [{ type: 'reasoning' }, message] };
  assert.equal(readResponseResource(refused, { request }), refused);
  for (const change of [{ role: 'user' }, { status: 'incomplete' }, { content: [{ ...part, refusal: ' ' }] },
    { content: [part, { type: 'output_text', text: 'answer' }] }]) {
    assert.throws(() => readResponseResource({ ...response, output: [{ ...message, ...change }] }, { request }),
      /Required direct/);
  }
  for (const status of ['incomplete', 'failed', 'cancelled']) {
    const diagnostic = { ...response, status, output: [] };
    assert.equal(readResponseResource(diagnostic, { request }), diagnostic);
  }
  request.prompt_cache_options = { prewarm: true };
  const empty = { ...response, output: [] };
  assert.equal(readResponseResource(empty, { request }), empty);
  assert.throws(() => readResponseResource(response, { request }), /cache/);
  const output = {...response, prompt_cache_options:{mode:'implicit',ttl:'30m'},
    prompt_cache_retention:'in_memory',usage:{input_tokens:1,output_tokens:0,total_tokens:1,
      input_tokens_details:{cached_tokens:0,cache_write_tokens:0},output_tokens_details:{reasoning_tokens:0}}};
  assert.throws(() => readResponseResource(output, { request }), /prewarm/);
});

test('program children neither consume nor satisfy the direct call limit', () => {
  const { request, response, call } = callFixture();
  const child = { ...call, id: 'fc_child', call_id: 'child', caller: { type: 'program', caller_id: 'p' } };
  response.output.unshift({ type: 'program', id: 'pr', call_id: 'p', code: 'run()', fingerprint: 'sealed' }, child);
  const tools = [{ type: 'programmatic_tool_calling' },
    { ...request.tools[0], allowed_callers: ['programmatic', 'direct'] }];
  const options = { tools, parallel_tool_calls: false, tool_choice: 'required' };
  assert.equal(readResponseResource(response, { request: options }), response);
  response.output.pop();
  response.output.shift(); // Continue the prior program without starting another one.
  options.previous_response_id = 'resp_old';
  response.previous_response_id = 'resp_old';
  options.tool_choice = request.tools[0];
  assert.throws(() => readResponseResource(response, { request: options }), /Required direct/);
});

test('a caller mutating its selector cannot change the policy of an active stream', async () => {
  const { request, response, events } = callFixture();
  const selector = { type: 'function', name: 'other' };
  request.tools.push({ ...selector });
  request.tool_choice = { type: 'allowed_tools', mode: 'auto', tools: [selector] };
  async function* stream() {
    selector.name = 'lookup';
    yield* events;
  }
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(stream(), { request, cursor }), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 0);
  await assert.rejects(readResponseTerminal(events.slice(1), { request, cursor }), /tool settings changed/);
  assert.equal(cursor.sequence_number, 0);
  selector.name = 'other';
  events[1].item.name = events[4].item.name = response.output[0].name = 'other';
  assert.equal(await readResponseTerminal(events.slice(1), { request, cursor }), response);
  assert.equal(cursor.sequence_number, 5);
});

test('resume binds history tools and approval evidence', async () => {
  const { request, events } = callFixture();
  const add = { type: 'additional_tools', id: 'a', tools: request.tools };
  const original = { input: [{ type: 'item_reference', id: 'a' }] };
  const history = { referenced_items: [add] };
  const decision = { type: 'mcp_approval_response', approval_request_id: 'auth', approve: false };
  const proposal = { type: 'mcp_approval_request', id: 'auth', server_label: 'docs', name: 'read', arguments: '{}' };
  for (const [opts, changed] of [
    [{ request: { input: [add] } }, { request: { input: [] } }],
    [{ request: original, toolHistory: history }, { request: original }],
    [{ request: { input: [decision] } }, { request: { input: [{ ...decision, approve: true }] } }],
    [{ request: { input: [decision] }, mcpApprovalRequests: [proposal] },
      { request: { input: [decision] }, mcpApprovalRequests: [{ ...proposal, name: 'other' }] }],
  ]) {
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal(events.slice(0, 1), { cursor, ...opts }), /before a terminal/);
    await assert.rejects(readResponseTerminal(events.slice(1), { cursor, ...changed }), /tool settings changed/);
    assert.equal(cursor.sequence_number, 0);
  }
});

test('completed calls need a matching declaration and direct selector', () => {
  const { request, response } = callFixture();
  for (const overrides of [{ tool_choice: 'none' }, { tools: [] },
    { tools: [{ type: 'custom', name: 'lookup' }] },
    { tool_choice: { type: 'function', name: 'other' } },
    { tools: [{ type: 'function', name: 'lookup', allowed_callers: ['programmatic'] }] }]) {
    assert.throws(() => readResponseResource(response, { request: { ...request, ...overrides } }),
      ResponseStreamProtocolError);
  }
  assert.equal(readResponseResource(response, { request }), response);
  assert.equal(readResponseResource(response), response);
});

test('dynamic history can supply tools but cannot override none', async () => {
  const { response, events } = callFixture();
  const request = { previous_response_id: 'resp_old', tools: [] };
  assert.throws(() => readResponseResource(response, { request }), /context/);
  response.previous_response_id = 'resp_old';
  assert.equal(readResponseResource(response, { request }), response);
  request.tool_choice = 'none';
  await assert.rejects(readResponseTerminal(events.slice(0, 2), { request, retrieveStored: () => response }),
    ResponseStreamProtocolError);
});

test('truncated arguments remain available for diagnostics', async () => {
  const { request, call, response, events } = callFixture();
  Object.assign(call, { arguments: '{', status: 'incomplete' });
  response.status = 'incomplete';
  const prefix = [...events.slice(0, 2), { type: 'response.incomplete', response }];
  await assert.rejects(readResponseTerminal(prefix, { request }), ResponseStreamProtocolError);
  prefix.at(-1).sequence_number = 2;
  await assert.rejects(readResponseTerminal(prefix, { request }), ResponseStreamProtocolError);
  const result = await readResponseTerminal(prefix.slice(0, 2), { request, retrieveStored: () => response });
  assert.equal(result.output[0], call);
});

function spoken() {
  const request = { q4t_audio: { format: 'pcm16', voice: 'Ryan' } };
  const item = { id: 'resp_say', object: 'response', status: 'completed',
    output: [{ type: 'message', role: 'assistant', content: [{ type: 'output_text', text: 'ok' }] }],
    q4t_audio: { format: 'pcm16', channels: 1, sample_rate_hz: 24000, data: 'AQI=',
      sha256: createHash('sha256').update(Buffer.from([1, 2])).digest('hex'), transcript: 'ok' } };
  const events = [
    { type: 'response.created', response: { id: item.id } },
    { type: 'response.audio.delta', delta: 'AQI=' },
    { type: 'response.audio.done' },
    { type: 'response.audio.transcript.delta', delta: 'ok' },
    { type: 'response.audio.transcript.done' },
    { type: 'response.completed', response: item },
  ].map((event, sequence_number) => ({ ...event, sequence_number }));
  return { request, item, events };
}

test('speech contract checks original options before dispatch and recovery', async () => {
  const call = {type:'function_call',id:'fc_a',call_id:'new',name:'read',arguments:'{}',status:'completed'};
  const response = {object:'response',id:'resp_a',status:'completed',output:[call]};
  const base = {input:'query',tools:[{type:'function',name:'read'}],stream:true};
  for (const voice of ['Ryan','😀'.repeat(256),{id:'private-voice'},{id:'猫'.repeat(256)}]) {
    const request = {...base,q4t_audio:{format:'pcm16',voice,ignored:undefined}};
    assert.deepEqual(responseClientCalls(response,{request}),[call]);
  }
  assert.deepEqual(responseClientCalls(response,{request:{...base,q4t_audio:undefined}}),[call]);
  const bad = [null,[],{},{format:'pcm16'},{voice:'Ryan'},{format:'wav',voice:'Ryan'},
    {format:'pcm16',voice:'Ryan',speed:1},...[null,1,'','a\0b','\ud800','😀'.repeat(257),[],{},
      {id:''},{id:'a\0b'},{id:'😀'.repeat(257)},{id:'private-voice',extra:true}].map(voice=>({format:'pcm16',voice}))];
  for (const q4t_audio of bad) {
    const request = {...base,q4t_audio};
    assert.throws(() => responseClientCalls(response,{request}),
      e => e instanceof ResponseStreamProtocolError && !e.message.includes('private-voice'));
    const cursor = new ResponseStreamCursor('resp_a',0);
    const client = {get responses() { assert.fail('unexpected SDK access'); }};
    for (const [read,opts] of [[retrieveStoredResponse,{responseId:'resp_a'}],
      [cancelBackgroundResponse,{responseId:'resp_a'}],[resumeStoredResponse,{cursor}],[replayStoredResponse,{cursor}]]) {
      await assert.rejects(read(client,{...request,background:true},{...opts,beta:true}),ResponseStreamProtocolError);
    }
    assert.deepEqual([cursor.sequence_number,cursor.terminal],[0,false]);
  }
});

test('speech contract rejects contradictory frames before fallback', async () => {
  const patches = ['item','agent','item_id','output_index','content_index','response'].map(k=>[1,{[k]:null}]);
  patches.push([2,{delta:null}],[3,{output_index:0}],[4,{delta:'bad'}]);
  for (const [i, extra] of patches) {
    const fixture = spoken();
    Object.assign(fixture.events[i],extra);
    for (const request of [fixture.request,undefined]) {
      const cursor = new ResponseStreamCursor();
      await assert.rejects(readResponseTerminal(fixture.events.slice(0,i+1),{request,cursor,
        retrieveStored: async()=>assert.fail('unexpected lookup')}),ResponseStreamProtocolError);
      assert.equal(cursor.sequence_number,0);
    }
  }
});

test('speech contract binds transcript, PCM and explicit omission', async () => {
  const {events,request,item} = spoken();
  const unexpected = async()=>assert.fail('unexpected lookup');
  assert.equal(await readResponseTerminal(events,{request:{}}),item);
  await assert.rejects(readResponseTerminal(events.slice(0,2),{request:{input:'query'},
    retrieveStored:unexpected}),/speech/);
  assert.throws(()=>readResponseResource(item,{request:{input:'query'}}),/speech/);
  assert.throws(()=>readResponseResource({...item,status:'cancelled',q4t_audio:null}),ResponseStreamProtocolError);
  for (const [i,replacement] of [[1,['AQI=','AQI=']],[1,['AQ==']],[3,['o','k']]]) {
    const copy = spoken().events;
    copy.splice(i,1,...replacement.map(delta=>({...copy[i],delta})));
    copy.forEach((event,j)=>event.sequence_number=j);
    await assert.rejects(readResponseTerminal(copy.slice(0,-1),{request,retrieveStored:unexpected}),
      ResponseStreamProtocolError);
  }
  const partial = spoken().events.slice(0,4);
  partial[3].delta = 'o';
  await assert.rejects(readResponseTerminal(partial,{request,retrieveStored:async()=>item}),ResponseStreamProtocolError);
  for (let start=1;start<=4;start++) {
    const cursor = new ResponseStreamCursor('resp_say',start);
    assert.equal(await readResponseTerminal(events.slice(start+1),{request,cursor}),item);
  }
});

test('speech contract resumes only on whole Base64 groups', async () => {
  const { request, item, events } = spoken();
  for (const [data, valid] of [['AAQIDAAA', false], ['AAQIDAAAAQIDAAAA', true]]) {
    const sha256 = createHash('sha256').update(Buffer.from(data, 'base64')).digest('hex');
    const result = { ...item, q4t_audio: { ...item.q4t_audio, data, sha256 } };
    const cursor = new ResponseStreamCursor(item.id, 4);
    const read = readResponseTerminal([{ ...events[1], sequence_number: 5, delta: 'AQID' }],
      { request, cursor, retrieveStored: () => result });
    if (valid) assert.equal(await read, result);
    else await assert.rejects(read, ResponseStreamProtocolError);
    assert.deepEqual([cursor.sequence_number, cursor.terminal], [4, false]);
  }
});

test('speech contract rejects a null receipt on progress', async () => {
  const { request, item, events } = spoken();
  for (const body of [request, {}]) {
    const cursor = new ResponseStreamCursor();
    let called = false;
    const start = { ...events[0], response: { id: item.id, q4t_audio: null } };
    await assert.rejects(readResponseTerminal([start], { request: body, cursor,
      retrieveStored: () => { called = true; return item; } }), ResponseStreamProtocolError);
    assert.deepEqual([called, cursor.sequence_number], [false, null]);
  }
});

test('speech contract binds an interrupted answer to its transcript', async () => {
  const { request, item, events } = spoken();
  for (const status of ['cancelled', 'failed']) {
    const result = { ...item, status };
    delete result.q4t_audio;
    for (const n of [4, 5]) {
      const read = frames => readResponseTerminal(frames, { request, retrieveStored: () => result });
      assert.equal(await read(events.slice(0, n)), result);
      const bad = structuredClone(events.slice(0, n));
      bad[3].delta = 'unrelated';
      await assert.rejects(read(bad), ResponseStreamProtocolError);
    }
  }
});

test('speech contract requires observed parent text before audio', async () => {
  const { request, item, events } = spoken();
  for (const kind of ['output_text', 'refusal']) {
    for (const before of [true, false]) {
      const marker = { type: 'response.' + kind + (before ? '.done' : '.delta') };
      marker[before ? kind === 'refusal' ? 'refusal' : 'text' : 'delta'] = 'ok';
      const frames = structuredClone(events.slice(0, 2));
      frames.splice(before ? 1 : 2, 0, marker);
      frames.forEach((event, n) => event.sequence_number = n);
      let called = false;
      await assert.rejects(readResponseTerminal(frames, { request,
        retrieveStored: () => { called = true; return item; } }), ResponseStreamProtocolError);
      assert.equal(called, false);
    }
  }
});

test('speech contract pending GET never carries audio', async () => {
  const { request, item } = spoken();
  const base = { id: 'resp_pending', object: 'response', status: 'queued', store: true, background: true,
    output: [], metadata: {} };
  for (const change of [{}, { q4t_audio: null }, { q4t_audio: item.q4t_audio }]) {
    let reads = 0;
    const client = { responses: { retrieve: async () => { reads++; return { ...base, ...change }; } } };
    await assert.rejects(retrieveStoredResponse(client, { ...request, input: 'Q', background: true },
      { responseId: base.id }), 'q4t_audio' in change ? ResponseStreamProtocolError : ResponsePending);
    assert.equal(reads, 1);
  }
});

test('speech contract EOF during audio binds visible text', async () => {
  const { request, item, events } = spoken();
  for (const delta of ['ok', 'o']) {
    const prefix = [events[0], { type: 'response.output_text.delta', sequence_number: 1, delta },
      { ...events[1], sequence_number: 2 }];
    const read = readResponseTerminal(prefix, { request, retrieveStored: () => item });
    if (delta === 'ok') assert.equal(await read, item);
    else await assert.rejects(read, ResponseStreamProtocolError);
  }
});

test('speech contract streaming requires parent bytes before PCM', async () => {
  const { request, item, events } = spoken();
  Object.assign(item.output[0], { id: 'msg_say', status: 'completed' });
  const added = { type: 'response.output_item.added', sequence_number: 1, output_index: 0,
    item: { type: 'message', role: 'assistant', content: [], status: 'in_progress', id: 'msg_say' } };
  for (const prefix of [[events[0]], [events[0], added]]) {
    let called = false;
    const audio = { ...events[1], sequence_number: prefix.length };
    await assert.rejects(readResponseTerminal([...prefix, audio], {
      request: { ...request, stream: true }, retrieveStored: () => { called = true; return item; },
    }), /open answer/);
    assert.equal(called, false);
  }
});

test('speech contract keeps only an unpadded PCM prefix on budget exhaustion', async () => {
  const {request, item} = spoken();
  const response = {id:item.id,object:'response',status:'incomplete',output:[]};
  for (let i=1;i<=4;i++) {
    const events = spoken().events.slice(0,i+1);
    events.push({type:'response.incomplete',response,sequence_number:events.length});
    await assert.rejects(readResponseTerminal(events,{request}),ResponseStreamProtocolError);
    if (i === 1) {
      events[1].delta = 'AQID';
      assert.equal(await readResponseTerminal(events,{request}),response);
    }
  }
});

test('a speech receipt must bind PCM16 samples to the final assistant text', () => {
  const { request, item } = spoken();
  assert.equal(readResponseResource(item), item);
  for (const patch of [{ channels: true }, { data: 'AQJ=' }, { sha256: 'b'.repeat(64) },
    { transcript: 'other' }, { format: 'wav' }]) {
    assert.throws(() => readResponseResource({ ...item, q4t_audio: { ...item.q4t_audio, ...patch } }),
      ResponseStreamProtocolError);
  }
  delete item.q4t_audio;
  assert.throws(() => readResponseResource(item, { request }), ResponseStreamProtocolError);
  item.status = 'incomplete';
  assert.equal(readResponseResource(item, { request }), item);
});

test('audio can be replayed after interruption or rejection', async () => {
  const { request, item, events } = spoken();
  const cursor = new ResponseStreamCursor();
  async function* broken() {
    yield* events.slice(0, -1);
    throw new Error('lost transport');
  }
  await assert.rejects(readResponseTerminal(broken(), { cursor, request }), /lost transport/);
  assert.equal(cursor.sequence_number, 0);
  events[1].delta = 'AAI=';
  await assert.rejects(readResponseTerminal(events.slice(1), { cursor, request }), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 0);
  events[1].delta = 'AQI=';
  assert.equal(await readResponseTerminal(events.slice(1), { cursor, request }), item);
  assert.equal(cursor.sequence_number, 5);
});

test('a matching speech receipt cannot replace a requested moderation decision', async () => {
  const { request, events } = spoken();
  request.moderation = { model: 'local' };
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(events, { cursor, request }), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 0);
});

test('score preserves explicit classifier errors and block requires a decision', async () => {
  const error = { type: 'error', code: 'unavailable', message: 'No classification' };
  const item = { id: 'resp_review', object: 'response', status: 'completed', output: [],
    moderation: { input: error, output: error },
    q4t_moderation_usage: { input_tokens: 0, output_tokens: 0, total_tokens: 0, model_steps: 0 } };
  const request = { moderation: { model: 'local', policy: { output: { mode: 'block' } } } };
  assert.equal(readResponseResource(item, { request: { moderation: { model: 'local' } } }), item);
  assert.throws(() => readResponseResource(item, { request }), ResponseStreamProtocolError);
  assert.throws(() => readResponseResource({ ...item, q4t_moderation_usage: null }), ResponseStreamProtocolError);
  const cursor = new ResponseStreamCursor();
  async function* stream() {
    yield { type: 'response.created', response: { id: item.id }, sequence_number: 0 };
    request.moderation.policy.output.mode = 'score';
    yield { type: 'response.completed', response: item, sequence_number: 1 };
  }
  await assert.rejects(readResponseTerminal(stream(), { cursor, request,
    retrieveStored() { assert.fail('unexpected retry'); } }),
  error => error instanceof ResponseStreamProtocolError && error.response_id === item.id);
  assert.equal(cursor.sequence_number, 0);
  Object.assign(item.q4t_moderation_usage, { input_tokens: 1, total_tokens: 1 });
  assert.throws(() => readResponseResource(item), ResponseStreamProtocolError);
});

test('stored lookup requires the same receipt but allows early cancellation', async () => {
  const request = { moderation: { model: 'local' } };
  const item = { id: 'resp_review', object: 'response', status: 'completed', output: [] };
  const cursor = new ResponseStreamCursor(item.id);
  const calls = [];
  const prefix = [{ type: 'response.output_text.delta', delta: 'visible', sequence_number: 0 }];
  await assert.rejects(readResponseTerminal(prefix, {
    cursor, request, retrieveStored(id) { calls.push(id); return item; }
  }), ResponseStreamProtocolError);
  assert.deepEqual(calls, [item.id]);
  assert.equal(cursor.saw_output, true);
  assert.throws(() => new ResponseStreamCursor(null, null, true), TypeError);
  for (const status of ['cancelled', 'failed']) {
    item.status = status;
    assert.equal(readResponseResource(item, { request }), item);
  }
  assert.throws(() => readResponseResource(item, { responseId: 'different' }), ResponseStreamProtocolError);
});

const runCancelled = { event: 'thread.run.cancelled', data: { id: 'r', thread_id: 't', status: 'cancelled' } };
const partial = { id: 'one', thread_id: 't', run_id: 'r', status: 'incomplete',
  incomplete_details: { reason: 'run_cancelled' }, content: [{ type: 'refusal' }] };
const messageIncomplete = { event: 'thread.message.incomplete', data: partial };
const messageCompleted = { event: 'thread.message.completed',
  data: { id: 'two', thread_id: 't', run_id: 'r', status: 'completed' } };
const messageDelta = { event: 'thread.message.delta', data: { id: 'one' } };

function annotatedAssistant(id = 'one', prefix = '😀') {
  const ref = { type: 'file_path', start_index: 1, end_index: 3, text: '图📁',
    file_path: { file_id: 'file_out' } };
  const fragment = (...content) => ({ event: 'thread.message.delta',
    data: { id, object: 'thread.message.delta', delta: { content } } });
  const text = { type: 'text', text: { value: prefix + '图📁', annotations: [ref] } };
  const refusal = { type: 'refusal', refusal: 'no' };
  const end = { ...partial, id, role: 'assistant', object: 'thread.message', content: [text, refusal] };
  return [
    fragment({ index: 0, type: 'text', text: { value: prefix } }),
    fragment({ index: 1, ...refusal }, { index: 0, type: 'text', text: { value: '图📁' } }),
    fragment({ index: 0, type: 'text', text: { annotations: [{ ...structuredClone(ref), index: 0 }] } }),
    { ...messageIncomplete, data: end }, runCancelled,
  ];
}

test('Assistant file paths use Unicode positions and snapshots survive SDK mutation', async () => {
  const events = annotatedAssistant();
  async function* stream() {
    for (const frame of events) {
      yield frame;
      if (frame === events[2]) {
        frame.data.delta.content[0].text.annotations[0].file_path.file_id = 'changed';
      }
    }
  }
  assert.equal((await readAssistantMessages(stream()))[0], events[3].data);
  await assert.rejects(readAssistantMessages(events), /Assistant annotation/);
});

test('Assistant citations bind matching deltas to the native file marker', async () => {
  const marker = '[file:file_x]';
  const end = 1 + marker.length;
  const ref = { type: 'file_citation', start_index: 1, end_index: end, text: marker,
    file_citation: { file_id: 'file_x' } };
  const point = { ...ref, start_index: end, text: '' };
  const later = { ...ref, start_index: end, end_index: end + marker.length };
  function read(...refs) {
    const events = annotatedAssistant();
    events[1].data.delta.content[1].text.value = marker.repeat(2);
    events[2].data.delta.content[0].text.annotations = refs.map((r, index) => ({ ...r, index }));
    events[3].data.content[0].text = { value: '😀' + marker.repeat(2), annotations: refs };
    return readAssistantMessages(events);
  }
  assert.equal((await read(later, point)).length, 1);
  for (const refs of [[ref, ref], [point, ref], [{ ...point, start_index: 1, end_index: 1 }],
    [{ ...point, file_citation: { file_id: 'file_y' } }],
    [{ ...ref, start_index: 2, text: marker.slice(1) }]]) {
    await assert.rejects(read(...refs), /Assistant/);
  }
});

test('Assistant matching invalid file paths are rejected', async () => {
  for (const key of ['thread_a', 'file_a/b', 'file_' + 'x'.repeat(124)]) {
    const events = annotatedAssistant();
    for (const part of [events[2].data.delta.content[0], events[3].data.content[0]]) {
      part.text.annotations[0].file_path.file_id = key;
    }
    await assert.rejects(readAssistantMessages(events), /Assistant/);
  }
});

test('Assistant fragments stay with their message and part across interleaving', async () => {
  const first = annotatedAssistant();
  const second = annotatedAssistant('two', 'x');
  const mixed = [first[0], ...second.slice(0, -1), ...first.slice(1)];
  assert.deepEqual(await readAssistantMessages(mixed), [first[3].data, second[3].data]);
  const a = first[0].data, b = second[0].data;
  [a.delta, b.delta] = [b.delta, a.delta];
  await assert.rejects(readAssistantMessages(mixed), /Assistant message/);
});

test('Assistant readers reject invalid positions and repeated annotation indices', async () => {
  for (const index of [true, -1, 2 ** 53, Number.MAX_SAFE_INTEGER, '0', null]) {
    for (const i of [0, 2]) {
      const events = annotatedAssistant();
      const part = events[i].data.delta.content[0];
      (i === 2 ? part.text.annotations[0] : part).index = index;
      await assert.rejects(readAssistantMessages(events), /Assistant/);
    }
  }
  const events = annotatedAssistant();
  events.splice(2, 0, events[2]);
  await assert.rejects(readAssistantMessages(events), /Assistant annotation index/);
});

test('Assistant native message content cannot be silently dropped or malformed', async () => {
  for (const delta of [null, { role: 'user' }, { content: 'bad' }, { content: [{}] },
    { content: [{ index: 0, type: 'text', text: { value: 2 } }] }]) {
    const events = annotatedAssistant();
    events[0].data.delta = delta;
    await assert.rejects(readAssistantMessages(events), /Assistant/);
  }
  const events = annotatedAssistant().slice(-2);
  await assert.rejects(readAssistantMessages(events), /Assistant message/);
  events[0].data.content = [{ type: 'text', text: { value: '', annotations: [] } }];
  assert.deepEqual(await readAssistantMessages(events), [events[0].data]);
});

test('Assistant SDK image references are compared without fetching them', async () => {
  for (const [type, key, id] of [['image_file', 'file_id', 'file_a'],
    ['image_url', 'url', 'https://example.invalid/a']]) {
    const image = { [key]: id, detail: 'low' };
    const part = { type, index: 0, [type]: { ...image } };
    const start = { event: 'thread.message.delta', data: { id: 'one', delta: { content: [part] } } };
    const end = { ...partial, content: [{ type, [type]: image }] };
    const events = [start, { ...messageIncomplete, data: end }, runCancelled];
    assert.deepEqual(await readAssistantMessages(events), [end]);
    for (const change of [{ [key]: 'different' }, { detail: 'auto' }]) {
      part[type] = { ...image, ...change };
      await assert.rejects(readAssistantMessages(events), /Assistant/);
    }
  }
});

test('Assistants return zero or more original messages in first-seen order', async () => {
  const result = await readAssistantMessages([messageDelta, messageCompleted, messageIncomplete, runCancelled]);
  assert.equal(result.length, 2);
  assert.equal(result[0], partial);
  assert.equal(result[1], messageCompleted.data);
  assert.deepEqual(await readAssistantMessages([runCancelled]), []);
});

test('truncated streams, duplicate terminals and cross-run or cross-thread messages fail', async () => {
  const other = { event: 'thread.run.created', data: { id: 'other', thread_id: 't' } };
  for (const events of [[], [messageDelta, runCancelled], [messageIncomplete],
    [other, runCancelled],
    [messageIncomplete, messageIncomplete, runCancelled], [runCancelled, messageCompleted],
    [messageIncomplete, runCancelled, runCancelled], [{ ...messageIncomplete, data: messageCompleted.data }, runCancelled],
    [{ ...messageIncomplete, data: { ...partial, run_id: 'other' } }, runCancelled],
    [{ ...messageIncomplete, data: { ...partial, thread_id: 'other' } }, runCancelled]]) {
    await assert.rejects(readAssistantMessages(events), /Assistant/);
  }
});

function assistantStep(id, status = 'created', calls = []) {
  return {event: 'thread.run.step.' + status, data: {
    id, run_id: 'r', thread_id: 't', assistant_id: 'a', type: 'tool_calls',
    status: status === 'created' ? 'in_progress' : status,
    step_details: {type: 'tool_calls', tool_calls: calls},
  }};
}
function assistantCall(id, values) {
  return {id, type: 'function', function: {name: 'lookup', arguments: '{}', ...values}};
}
function assistantFinish(...calls) {
  const status = calls.length ? 'requires_action' : 'completed';
  const data = {id: 'r', thread_id: 't', assistant_id: 'a', status};
  if (calls.length) data.required_action = {type: 'submit_tool_outputs', submit_tool_outputs: {tool_calls: calls}};
  return {event: 'thread.run.' + status, data};
}
test('interleaved Assistant function arguments bind to their original step', async () => {
  function delta(step, text, id) {
    const call = {type: 'function', index: 0, function: {arguments: text}};
    if (id) Object.assign(call, {id, function: {name: 'lookup', arguments: text}});
    return {event: 'thread.run.step.delta', data: {id: step, delta: {
      step_details: {type: 'tool_calls', tool_calls: [call]},
    }}};
  }
  const events = [assistantStep('x'), assistantStep('y'), delta('x', '{', 'one'),
    delta('y', '{}', 'two'), delta('x', '}')];
  const end = assistantFinish(assistantCall('one'), assistantCall('two'));
  assert.deepEqual(await readAssistantMessages([...events, end]), []);
  await assert.rejects(readAssistantMessages([assistantStep('x'), delta('x', '[]', 'one'),
    assistantFinish(assistantCall('one', { arguments: '[]' }))]), /Assistant arguments JSON/);
  for (const invalid of [[...events.slice(1), end], [...events.slice(0, -1), delta('y', '}'), end],
    [...events, assistantFinish()], [...events, assistantFinish(assistantCall('two'), assistantCall('one'))],
    [...events, delta('x', '', 'other'), end]]) {
    await assert.rejects(readAssistantMessages(invalid), /Assistant/);
  }
});
test('Assistant output text is frozen and must settle once per submitted ID', async () => {
  const toolOutputs = [{tool_call_id: 'one', output: ''}, {tool_call_id: 'two', output: '42'}];
  const first = assistantStep('x', 'completed', [assistantCall('one', {output: ''})]);
  const second = assistantStep('y', 'completed', [assistantCall('two', {output: '42'})]);
  assert.deepEqual(await readAssistantMessages([second, first, assistantFinish()], {toolOutputs}), []);
  for (const partial of [[first], [first, first, second], [first, second, assistantStep('z')]]) {
    await assert.rejects(readAssistantMessages([...partial, assistantFinish()], {toolOutputs}), /Assistant/);
  }
  await assert.rejects(readAssistantMessages([first, assistantFinish()],
    {toolOutputs: [toolOutputs[0], toolOutputs[0]]}), /Assistant/);
  async function* altered() {
    toolOutputs[1].output = '43';
    yield first;
    yield assistantStep('y', 'completed', [assistantCall('two', {output: '43'})]);
    yield assistantFinish();
  }
  await assert.rejects(readAssistantMessages(altered(), {toolOutputs}), /Assistant tool result/);
});

test('an Assistants error retains the original SDK event and payload', async () => {
  const frame = { event: 'error', data: { message: 'lookup required', code: 'lookup' } };
  await assert.rejects(readAssistantMessages([messageDelta, frame]), error =>
    error instanceof AssistantStreamError && error.message === frame.data.message &&
    error.event === frame && error.data === frame.data);
});

test('a late Assistants transport error propagates with its identity', async () => {
  const failure = new Error('lost upstream');
  async function* interrupted() {
    yield runCancelled;
    throw failure;
  }
  await assert.rejects(readAssistantMessages(interrupted()), error => error === failure);
});

test('the default reader rejects an untagged event before success', async () => {
  const response = { id: 'resp_1', status: 'completed' };
  const events = [{ type: 'response.created', response }, {}, { type: 'response.completed', response }];
  await assert.rejects(readResponseTerminal(events), error =>
    error instanceof ResponseStreamProtocolError && error.response_id === response.id);
});

test('history and resolved references bind the client tool result before delivery', () => {
  const call = {id:'f',type:'function_call',name:'lookup',call_id:'new',arguments:'{}'};
  const prior = {...call,id:'old_fn',call_id:'prior'};
  const row = {type:'function_call_output',id:'done',call_id:'prior',status:'completed',output:'42'};
  const base = {object:'response',id:'r',status:'completed',output:[row,call]};
  const body = {input:'question',tools:[{type:'function',name:'lookup'}]};
  const next = {type:'function_call_output',call_id:'new',output:'43'};
  const follow = {previous_response_id:'r',input:[next]};
  const ref = {...body,input:[{type:'item_reference',id:'old_fn'}]};
  const stored = {...body,previous_response_id:'p'};
  const patch = {type:'apply_patch_call',id:'edit',call_id:'prior',status:'completed',
    operation:{type:'create_file',path:'a',diff:'text'}};
  const done = {type:'apply_patch_call_output',id:'reply',call_id:'prior',status:'failed',output:null};
  const opaque = {type:'item_reference',id:'i'};
  for (const [request,toolHistory,ok] of [
    [body,undefined,false], [{...body,input:[prior]},undefined,true],
    [{...body,input:[patch,done,opaque]},undefined,false],
    [{...body,input:[opaque,done]},undefined,false],
    [{...body,input:[patch,opaque]},undefined,false],
    [{...body,input:[prior,opaque,done]},undefined,false],
    [{...body,input:[{...prior,id:'q',call_id:'unknown'}]},undefined,false],
    [stored,undefined,true],
    [stored,{inherited:{previous_response_id:'p',items:[prior]}},true],
    [stored,{inherited:{previous_response_id:'p',items:[]}},false],
    [ref,undefined,true], [ref,{referenced_items:[prior]},true],
    [ref,{referenced_items:[{...prior,call_id:'unknown'}]},false],
  ]) {
    const opts = {request,responseId:'r',toolHistory};
    const response = request === stored ? {...base,previous_response_id:'p'} : base;
    const values = new Map([['new','43']]);
    if (ok) assert.deepEqual(responseClientCalls(response,opts),[call]);
    else assert.throws(() => responseClientCalls(response,opts),/historical tool result/);
    for (const [run,expected] of [[() => responseToolOutputs(response,values,opts),[next]],
      [() => verifiedResponseToolSubmission(response,values,follow,opts),follow]]) {
      if (!toolHistory && [ref,stored].includes(request)) assert.throws(run,/original tool declaration/);
      else if (ok) assert.deepEqual(run(),expected);
      else assert.throws(run,/historical tool result/);
    }
  }
});

test('capture the previous tool owner before reading events or structured text', async () => {
  const prior = {type:'function_call',id:'prev_fn',call_id:'before',name:'read',arguments:'{}'};
  const row = {type:'function_call_output',id:'done',call_id:'after',output:'1',status:'completed'};
  const message = {type:'message',role:'assistant',status:'completed',content:[{type:'output_text',text:'{}'}]};
  const response = {object:'response',id:'r',status:'completed',output:[row,message]};
  const request = {input:[prior],text:{format:{type:'json_object'}}};
  assert.throws(() => responseStructuredText(response,{request}),/historical tool result/);
  async function* events() {
    prior.call_id = 'after';
    yield {type:'response.completed',response,sequence_number:3};
  }
  const cursor = new ResponseStreamCursor('r',2);
  await assert.rejects(readResponseTerminal(events(),{request,cursor}),/historical tool result/);
  assert.deepEqual([cursor.sequence_number,cursor.terminal],[2,false]);
  assert.equal(responseStructuredText(response,{request}),'{}');
});

test('freeze a visible historical result before a typed answer or dispatch', async () => {
  const prior = {type:'function_call',id:'old',call_id:'prev',name:'read',arguments:'{}'};
  const parts = [{type:'input_text',text:'record'},{type:'input_image',detail:'low',file_id:'f'}];
  const row = {type:'function_call_output',id:'out',call_id:'prev',output:parts,status:'completed'};
  const request = {input:[prior,structuredClone(row)],text:{format:{type:'json_object'}}};
  const message = {type:'message',role:'assistant',status:'completed',content:[{type:'output_text',text:'{}'}]};
  const resource = {object:'response',id:'r',status:'completed',output:[row,message]};
  const projected = {...row};
  delete projected.call_id;
  for (const result of [row,projected]) {
    const response = {...resource,output:[result,message]};
    assert.equal(responseStructuredText(response,{request}),'{}');
    for (const change of [{output:[...parts].reverse()},{status:'incomplete'},{output:'record'},
        {name:'wrong'},{namespace:'wrong'},{caller:{type:'program',caller_id:'p'}}]) {
      const bad = {...response,output:[{...result,...change},message]};
      assert.throws(() => responseStructuredText(bad,{request}),/historical tool result/);
      const cursor = new ResponseStreamCursor('r',2);
      const event = {type:'response.completed',response:bad,sequence_number:3};
      await assert.rejects(readResponseTerminal([event],{request,cursor}),/historical tool result/);
      assert.deepEqual([cursor.sequence_number,cursor.terminal],[2,false]);
    }
  }
  const duplicate = {...row,id:'another'};
  for (const pair of [[projected,duplicate],[duplicate,projected]]) {
    const bad = {...resource,output:[...pair,message]};
    assert.throws(() => responseStructuredText(bad,{request}),ResponseStreamProtocolError);
  }
  const hidden = {...request,input:[prior,row,duplicate]};
  assert.throws(() => responseStructuredText({...resource,output:[projected,message]},
    {request:hidden}),ResponseStreamProtocolError);
  for (const change of [{id:'other'},{call_id:'unknown'}]) {
    const bad = {...resource,output:[{...row,...change},message]};
    const partial = {...request,input:[{type:'item_reference',id:'i'},row]};
    assert.throws(() => responseStructuredText(bad,{request:partial}),/historical tool result/);
  }
  async function* events() {
    request.input[1].output[0].text = 'record';
    yield {type:'response.completed',response:resource,sequence_number:3};
  }
  request.input[1].output[0].text = 'original';
  const cursor = new ResponseStreamCursor('r',2);
  await assert.rejects(readResponseTerminal(events(),{request,cursor}),/historical tool result/);
  assert.deepEqual([cursor.sequence_number,cursor.terminal],[2,false]);
});

test('output tags and client receipts are checked before delivery', () => {
  const { response, request } = structuredFixture('{"n":7}');
  const { call } = callFixture();
  const result = {type:'function_call_output', id:'prior', status:'completed', output:'ok'};
  const approval = {type:'mcp_approval_response', id:'a', request_id:'q', approval_request_id:'q', approve:true};
  const supplied = {...request, tools:[{name:'lookup', type:'function'}]};
  const view = (...output) => ({...response, output});
  for (const item of [null, 7, [], {}, {type:[]}, {type:'configuration_update',id:'c'},
    {type:'unrecognized'}, {type:'__proto__'}, {type:'compaction',id:'c'}, {...approval,request_id:'wrong'}]) {
    assert.throws(() => responseClientCalls(view(call,item), {request:supplied}), ResponseStreamProtocolError);
    assert.throws(() => responseStructuredText(view(item,...response.output), {request}), ResponseStreamProtocolError);
  }
  for (const row of [result, {...result,call_id:call.call_id},
    {...result,type:'custom_tool_call_output',call_id:call.call_id}]) {
    assert.throws(() => responseClientCalls(view(call,row), {request:supplied}), /conflicts with result/);
  }
  const prior = {...result,call_id:'prior'};
  assert.deepEqual(responseClientCalls(view(prior,call), {request:supplied}), [call]);
  const action = {type:'computer_call', id:'c', pending_safety_checks:[], status:'completed'};
  for (const call_id of ['', 'bad id', 'bad\n', 'x'.repeat(129)]) {
    assert.throws(() => responseClientCalls(view(call,{...action,call_id})), /computer call ID/);
  }
  assert.throws(() => responseClientCalls(view(call,{...action,call_id:'a'.repeat(128)})),ResponseStreamProtocolError);
  const valid = {...action,call_id:'a'.repeat(128),actions:[{type:'screenshot'}]};
  assert.deepEqual(responseClientCalls(view(call,valid)), [call]);
  for (const row of [{...result,call_id:''}, {...result,type:'custom_tool_call_output',call_id:''},
    {...approval,request_id:'',approval_request_id:''}]) {
    assert.throws(() => responseStructuredText(view(row,...response.output), {request}), ResponseStreamProtocolError);
  }
  assert.equal(responseStructuredText(view(result,...response.output), {request}), '{"n":7}');
  assert.deepEqual(responseClientCalls(view({type:'reasoning'},call)), [call]);
  for (const item of [{type:'reasoning', id:5}, {type:'reasoning', summary:'bad'},
    {type:'reasoning', content:[{}]}, {type:'message', content:5}, {type:'message', role:'user'},
    {type:'compaction', id:'s', encrypted_content:''},
    {type:'computer_call', id:'c', call_id:call.call_id, pending_safety_checks:[], status:'completed'}]) {
    assert.throws(() => responseClientCalls(view(call,item)), ResponseStreamProtocolError);
  }
  assert.throws(() => responseClientCalls(view(prior,call,{...prior,id:'again'})), /Duplicate client result/);
  assert.equal(responseStructuredText(view(approval,...response.output), {request}), '{"n":7}');
  for (const output of [null, 'text', {}]) {
    assert.throws(() => readResponseResource({...response,output}), ResponseStreamProtocolError);
  }
});

test('supplemental output stays bound across stream and stored lookup', async () => {
  const item = {type:'compaction',id:'seal',encrypted_content:'recorded'};
  const event = {type:'response.output_item.done', item, output_index:0, sequence_number:3};
  const resource = {object:'response',id:'resp_a',status:'completed',output:[item]};
  for (const output of [[], [{...item,id:'other'}], [{...item,encrypted_content:'changed'}]]) {
    const cursor = new ResponseStreamCursor(resource.id,2);
    await assert.rejects(readResponseTerminal([event], {cursor,
      retrieveStored:()=>({...resource,output})}), /changed at terminal/);
    assert.equal(cursor.sequence_number,2);
    assert.equal(cursor.terminal,false);
  }
  const cursor = new ResponseStreamCursor(resource.id,2);
  await assert.rejects(readResponseTerminal([{...event,item:{type:'invented'}}], {cursor}), /item type/);
  assert.equal(await readResponseTerminal([event,{type:'response.completed', response:resource, sequence_number:4}],
    {cursor}),resource);
  assert.equal(cursor.sequence_number,4);
});

test('published results cannot change the settled action or the approval on lookup', async () => {
  for (const item of [
    {type:'function_call_output',id:'r',status:'completed',call_id:'old',output:'ran'},
    {type:'mcp_approval_response',id:'r',approval_request_id:'a',request_id:'a',approve:true}]) {
    const changed = item.approve ? {...item,approve:false} : {...item,call_id:'new'};
    const event = {type:'response.output_item.added',item,output_index:0,sequence_number:3};
    const saved = {object:'response',id:'resp_a',status:'completed',output:[changed]};
    const cursor = new ResponseStreamCursor('resp_a',2);
    await assert.rejects(readResponseTerminal([event], {cursor,retrieveStored:()=>saved}), /changed at terminal/);
    const done = {...event,type:'response.output_item.done',item:changed,sequence_number:4};
    await assert.rejects(readResponseTerminal([event,done], {cursor}), /changed in stream/);
    assert.equal(cursor.sequence_number,2);
    const good = {...saved,output:[item]};
    assert.equal(await readResponseTerminal([event], {cursor,retrieveStored:()=>good}),good);
  }
});

test('completed, failed and incomplete keep the original resource', async () => {
  for (const status of ['completed', 'failed', 'incomplete']) {
    const response = { id: 'resp_1', status, output: [{ arguments: '{' }] };
    assert.equal(await readResponseTerminal([{ type: 'response.' + status, response }]), response);
  }
});

test('in-band errors preserve lookup details and transport errors propagate', async () => {
  const response = { id: 'resp_1', status: 'completed' };
  const event = { type: 'error', code: 'object_commit_unknown', param: null,
    message: 'Retrieve resp_1 before retrying', sequence_number: 16 };
  await assert.rejects(readResponseTerminal([{ type: 'response.created', response }, event]),
    ResponseStreamProtocolError);
  const active = { type: 'response.created', response: { id: response.id, status: 'in_progress' } };
  await assert.rejects(readResponseTerminal([active, event]), error =>
    error instanceof ResponseStreamError && error.event === event && error.response_id === 'resp_1'
    && error.message === event.message && error.code === event.code && error.sequence_number === 16 && error.param === null);
  await assert.rejects(readResponseTerminal([{ type: 'response.completed', response }, event]), error =>
    error instanceof ResponseStreamError && error.event === event);
  const failure = new Error('connection lost');
  async function* broken() {
    yield { type: 'response.completed', response };
    throw failure;
  }
  await assert.rejects(readResponseTerminal(broken()), error => error === failure);
});

test('a missing, duplicated or contradictory terminal cannot be committed', async () => {
  const response = { id: 'resp_1', status: 'completed' };
  const final = { type: 'response.completed', response };
  for (const events of [[], [final, final], [final, { type: 'response.in_progress' }],
    [{ type: 'response.failed', response }], [{ type: 'response.completed' }],
    [{ type: 'response.completed', response: { id: 'other', status: 'completed' } }]]) {
    await assert.rejects(readResponseTerminal(events, { responseId: 'resp_1' }), error =>
      error instanceof ResponseStreamProtocolError && error.response_id === 'resp_1');
  }
});

const created = { type: 'response.created', response: { id: 'resp_a' }, sequence_number: 0 };
const delta = { type: 'response.output_text.delta', delta: 'x', sequence_number: 1 };
const final = { type: 'response.completed', response: { id: 'resp_a', status: 'completed' }, sequence_number: 2 };

test('default sequence checks run before accepting success or looking it up', async () => {
  const opts = { retrieveStored: () => assert.fail('unexpected GET') };
  for (const sequence_number of [0, 2, -1, true, 1.5, '1', null, 2 ** 53]) {
    await assert.rejects(readResponseTerminal([created, { ...delta, sequence_number }], opts),
      ResponseStreamProtocolError);
  }
  for (const events of [[created, final], [{ type: created.type, response: created.response }, delta],
    [created, { type: delta.type, delta: 'x' }]]) {
    await assert.rejects(readResponseTerminal(events, opts), ResponseStreamProtocolError);
  }
  assert.equal(await readResponseTerminal([created, delta, final]), final.response);
});

test('reusing a cursor retains verified progress across disconnects', async () => {
  const cursor = new ResponseStreamCursor();
  const running = { ...created, type: 'response.in_progress', sequence_number: 1 };
  await assert.rejects(readResponseTerminal([created, running], { cursor }), /ended before/);
  await assert.rejects(readResponseTerminal([{ ...running, sequence_number: 2 },
    { ...final, sequence_number: 3 }], { cursor }), /transition/);
  assert.equal(cursor.sequence_number, 1);
  assert.equal(await readResponseTerminal([final], { cursor }), final.response);
  await assert.rejects(readResponseTerminal([{ ...final, sequence_number: 3 }], { cursor }), /after terminal/);
  assert.equal(cursor.sequence_number, 2);
});

test('progress snapshots and transitions must be valid before the cursor advances', async () => {
  const active = { id: 'resp_a', object: 'response', status: 'in_progress', output: [], created_at: 1 };
  const start = { ...created, response: active };
  const running = { type: 'response.in_progress', sequence_number: 1, response: active };
  const queued = { ...running, type: 'response.queued', response: { ...active, status: 'queued' } };
  const queue = [{ ...start, response: queued.response }, queued, { ...running, sequence_number: 2 },
    { ...final, sequence_number: 3 }];
  assert.equal(await readResponseTerminal(queue), final.response);
  assert.equal(await readResponseTerminal(queue.slice(1),
    { cursor: new ResponseStreamCursor('resp_a', 0) }), final.response);
  const invalid = [queued, { ...start, sequence_number: 1 }];
  for (const patch of [{ status: 'failed' }, { status: 'queued' }, { status: null }, { output: {} },
    { output: [{type:'message'}] }, { output_text:'bad' }, { q4t_audio:{} },
    { object: 'thread' }, { error: {} }, { completed_at: 1 }, { incomplete_details: {} }]) {
    invalid.push({ ...running, response: { ...active, ...patch } });
  }
  for (const omitted of ['status', 'object', 'output']) {
    const response = { ...active };
    delete response[omitted];
    invalid.push({ ...running, response });
  }
  for (const bad of invalid) {
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal([start, bad],
      { cursor, retrieveStored: () => assert.fail('unexpected GET') }),
    err => err instanceof ResponseStreamProtocolError && err.response_id === active.id);
    assert.equal(cursor.sequence_number, 0);
    assert.equal(await readResponseTerminal([running, final], { cursor }), final.response);
  }
  for (const prefix of [[queue[0], queued, { ...queued, sequence_number: 2 }], [start, running, queue[2]],
    [start, delta, queue[2]]]) {
    await assert.rejects(readResponseTerminal([...prefix, queue[3]]), ResponseStreamProtocolError);
  }
  await assert.rejects(readResponseTerminal([{ type: start.type, response: active },
    { type: final.type, response: final.response }]), ResponseStreamProtocolError);
});

test('a late socket failure leaves the terminal eligible for explicit retrieval', async () => {
  const failure = Object.freeze(new Error('transport closed'));
  const cursor = new ResponseStreamCursor();
  async function* interrupted() {
    yield* [created, delta, final];
    throw failure;
  }
  await assert.rejects(readResponseTerminal(interrupted(), { cursor }), error => error === failure);
  assert.deepEqual([cursor.response_id, cursor.sequence_number], ['resp_a', 1]);
  const saved = new ResponseStreamCursor(cursor.response_id, cursor.sequence_number);
  assert.equal(await readResponseTerminal([final], { cursor: saved }), final.response);
  assert.equal(saved.sequence_number, 2);
});

test('gaps, duplicate events, invalid fields and foreign resources cannot advance a cursor', async () => {
  const bad = [0, 2, true, -1, 2 ** 53, undefined, '1'].map(n => ({ ...delta, sequence_number: n }));
  bad.push({ ...delta, type: [] }, { ...delta, type: '' }, { ...created, sequence_number: 1, response: { id: 'other' } },
    { ...final, sequence_number: 1, type: 'response.failed' });
  for (const event of bad) {
    const cursor = new ResponseStreamCursor('resp_a', 0);
    await assert.rejects(readResponseTerminal([event], { cursor }), ResponseStreamProtocolError);
    assert.deepEqual([cursor.response_id, cursor.sequence_number], ['resp_a', 0]);
  }
  const fresh = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal([{ ...delta, sequence_number: 0 }], { cursor: fresh }), ResponseStreamProtocolError);
  assert.deepEqual([fresh.response_id, fresh.sequence_number], [null, null]);
});

test('invalid persisted positions and an explicit conflicting ID are rejected', async () => {
  for (const args of [[null, 0], ['', null], [1, null], ['resp_a', false], ['resp_a', -1],
    ['resp_a', 2 ** 53], ['resp_a', 1.5]]) assert.throws(() => new ResponseStreamCursor(...args), TypeError);
  const cursor = new ResponseStreamCursor('resp_a');
  await assert.rejects(readResponseTerminal([], { responseId: 'other', cursor }), ResponseStreamProtocolError);
  assert.deepEqual([cursor.response_id, cursor.sequence_number], ['resp_a', null]);
});

test('an in-band error after the terminal retains the event and the preceding checkpoint', async () => {
  const cursor = new ResponseStreamCursor();
  const event = { type: 'error', message: 'transaction outcome unknown', sequence_number: 3 };
  await assert.rejects(readResponseTerminal([created, delta, final, event], { cursor }), error =>
    error instanceof ResponseStreamError && error.event === event && error.sequence_number === 3);
  assert.deepEqual([cursor.response_id, cursor.sequence_number], ['resp_a', 1]);
});

test('a fresh checkpoint can replay a terminal-only resource after transport loss', async () => {
  const failure = new Error('connection lost');
  async function* interrupted(prefix) { yield* prefix; throw failure; }
  for (const status of ['completed', 'failed', 'incomplete']) {
    const event = { type: 'response.' + status, response: { id: 'resp_a', status }, sequence_number: 0 };
    const cursor = new ResponseStreamCursor();
    for (const [prefix, id] of [[[], null], [[event], 'resp_a']]) {
      await assert.rejects(readResponseTerminal(interrupted(prefix), { cursor }), error => error === failure);
      assert.deepEqual([cursor.response_id, cursor.sequence_number], [id, null]);
    }
    assert.equal(await readResponseTerminal([event], { cursor }), event.response);
    assert.equal(cursor.sequence_number, 0);
  }
});

test('a clean tail can resolve its final stored resource exactly once', async () => {
  for (const status of ['cancelled', 'failed', 'incomplete', 'completed']) {
    const resource = { object: 'response', id: 'resp_a', status };
    const cursor = new ResponseStreamCursor('resp_a', 0);
    const ids = [];
    const retrieveStored = async id => { ids.push(id); return resource; };
    assert.equal(await readResponseTerminal([delta], { cursor, retrieveStored }), resource);
    assert.deepEqual(ids, ['resp_a']);
    assert.equal(cursor.sequence_number, 1);
  }
});

test('only a matching stored Response with a terminal status can finish the stream', async () => {
  for (const fields of [{ id: 'other' }, { object: 'conversation' }, { status: 'queued' },
    { status: 'in_progress' }, { status: null }, { status: [] }]) {
    const resource = { object: 'response', id: 'resp_a', status: 'completed', ...fields };
    await assert.rejects(readResponseTerminal([], { responseId: 'resp_a', retrieveStored: () => resource }),
      e => e instanceof ResponseStreamProtocolError && e.response_id === 'resp_a');
  }
});

test('lookup preserves transport, protocol, in-band and HTTP errors', async () => {
  const unexpected = () => assert.fail('unexpected lookup');
  await assert.rejects(readResponseTerminal([final], { retrieveStored: unexpected }), ResponseStreamProtocolError);
  assert.equal(await readResponseTerminal([{ ...final, sequence_number: 0 }],
    { retrieveStored: unexpected }), final.response);
  await assert.rejects(readResponseTerminal([], { retrieveStored: unexpected }), ResponseStreamProtocolError);
  for (const event of [null, {}, { type: [] }]) {
    await assert.rejects(readResponseTerminal([event], { responseId: 'resp_a', retrieveStored: unexpected }),
      ResponseStreamProtocolError);
  }
  const cursor = new ResponseStreamCursor('resp_a', 0);
  const options = { cursor, retrieveStored: unexpected };
  await assert.rejects(readResponseTerminal([{ ...delta, sequence_number: 2 }], options), ResponseStreamProtocolError);
  await assert.rejects(readResponseTerminal([{ type: 'error' }], options), ResponseStreamError);
  const fault = new Error('connection closed');
  async function* broken() { yield delta; throw fault; }
  await assert.rejects(readResponseTerminal(broken(), options), e => e === fault);
  await assert.rejects(readResponseTerminal([], { cursor, retrieveStored() { throw fault; } }), e => e === fault);
  assert.equal(cursor.sequence_number, 1);
});

function programFixture() {
  const program = { type: 'program', id: 'p1', call_id: 'parent', code: 'text(42)', fingerprint: 'seal' };
  const result = { type: 'program_output', id: 'p2', call_id: 'parent', result: '42', status: 'completed' };
  const child = { type: 'function_call', id: 'fc', call_id: 'c', arguments: '{}', name: 'read',
    caller: { type: 'program', caller_id: 'parent' } };
  const request = { input: 'go', tools: [{ type: 'programmatic_tool_calling' }] };
  const response = { object: 'response', id: 'r', status: 'completed', output: [program, result] };
  return { program, result, child, request, response };
}

function dispatchCase() {
  const { program, child, request, response } = programFixture();
  const tool = { type:'function', name:'read', allowed_callers:['programmatic'], output_schema:{type:'boolean'},
    parameters:{ type:'object', properties:{}, required:[], additionalProperties:false } };
  const source = { ...request, tools:[...request.tools, tool], parallel_tool_calls:false };
  const original = { ...response, id:'first', tools:structuredClone(source.tools), output:structuredClone([program, child]) };
  const dispatch = { request:source, response_id:'first', response:original };
  const receipt = { type:'function_call_output', call_id:'c', output:'true', caller:child.caller };
  const override = { ...tool, parameters:{type:'object'}, strict:false, output_schema:{type:'integer'} };
  const follow = { input:[receipt], previous_response_id:'first', tools:[override] };
  const toolHistory = { inherited:{previous_response_id:'first', items:structuredClone(original.output)},
    program_dispatches:[dispatch] };
  const reply = { ...response, previous_response_id:'first', output:[{...child, id:'next', call_id:'n'}] };
  return { reply, options:{request:follow, responseId:'r', toolHistory} };
}

test('original program bound across response and conversation writes', () => {
  for (const target of ['previous_response_id','conversation']) {
    const { reply, options } = dispatchCase();
    const { toolHistory, request } = options;
    if (target === 'conversation') {
      for (const row of [reply, toolHistory.inherited, request]) {
        delete row.previous_response_id;
        row.conversation = 'conv_1';
      }
      reply.conversation = {id:'conv_1'};
    }
    const before = structuredClone({reply, options});
    assert.deepEqual(responseClientCalls(reply, options), reply.output);
    const results = new Map([['n','false']]);
    const output = responseToolOutputs(reply, results, options);
    assert.deepEqual(output, [{type:'function_call_output', call_id:'n', caller:reply.output[0].caller, output:'false'}]);
    const body = { input:output, [target]:target === 'previous_response_id' ? 'r' : 'conv_1' };
    assert.deepEqual(verifiedResponseToolSubmission(reply, results, body, options), body);
    if (target === 'conversation') {
      const batch = {items:output};
      assert.deepEqual(verifiedResponseToolSubmission(reply, results, batch,
        {...options, conversationId:'conv_1'}), batch);
    }
    for (const bad of [[['n','1']], [['c','false']], [['n','true'],['c','false']]]) {
      assert.throws(() => responseToolOutputs(reply, new Map(bad), options), ResponseStreamProtocolError);
    }
    assert.throws(() => responseToolOutputs(reply, results, {...options, confirmedCallIds:['n']}),
      ResponseStreamProtocolError);
    for (const key of ['program_dispatches', 'programDispatches', 'tool_history', 'toolHistory',
                       'submission_targets', 'submissionTargets', 'call_ids', 'stored_items', 'resolved_items']) {
      assert.throws(() => verifiedResponseToolSubmission(reply, results, {...body, [key]:toolHistory}, options),
        ResponseStreamProtocolError);
    }
    assert.deepEqual({reply, options}, before);
    delete toolHistory.program_dispatches;
    assert.deepEqual(responseClientCalls(reply, options), reply.output);
    assert.throws(() => responseToolOutputs(reply, results, options), /original program/);
  }
});

test('reject mismatched program original and altered history', () => {
  for (const change of ['empty','duplicate','nested','echo','request','source-id','response-id','status',
    'snapshot','code','old-id','old-arg','old-result','unknown','ended','same-id','opaque','absent',
    'not-inherited','untrusted','oversized','stale','no-child-grant']) {
    const { reply, options } = dispatchCase();
    const history = options.toolHistory;
    const proofs = history.program_dispatches;
    const [proof] = proofs;
    const origin = proof.response;
    const [program, child] = history.inherited.items;
    if (change === 'empty') proofs.length = 0;
    if (change === 'duplicate') proofs.push(structuredClone(proof));
    if (change === 'nested') proof.tool_history = {program_dispatches:[]};
    if (change === 'echo') origin.tools[1].output_schema = {type:'integer'};
    if (change === 'request') delete proof.request.tools[1].output_schema;
    if (change === 'source-id') proof.response_id = 'wrong';
    if (change === 'response-id') origin.id = 'wrong';
    if (change === 'status') origin.status = 'failed';
    if (change === 'snapshot') program.fingerprint = 'other';
    if (change === 'code') program.code = 'other';
    if (change === 'old-id') child.id = 'changed';
    if (change === 'old-arg') child.arguments = '{ }';
    if (change === 'old-result') options.request.input[0].output = '1';
    if (change === 'unknown') {
      history.inherited.items.push({...program, id:'q', call_id:'q'});
      reply.output[0].caller = {type:'program',caller_id:'q'};
    }
    if (change === 'ended') {
      options.request.input.push(programFixture().result);
      reply.output = [];
    }
    if (change === 'same-id') origin.id = proof.response_id = 'r';
    if (change === 'opaque') proof.request.previous_response_id = 'hidden';
    if (change === 'absent') delete history.inherited;
    if (change === 'not-inherited') {
      options.request.input = [...history.inherited.items, ...options.request.input];
      history.inherited.items = [];
    }
    if (change === 'untrusted') delete proof.request;
    if (change === 'oversized') proofs.push(...Array(64).fill(proof));
    if (change === 'stale') delete origin.tools;
    if (change === 'no-child-grant') {
      for (const row of [origin, proof.request]) row.tools[1].allowed_callers = ['direct'];
    }
    assert.throws(() => readResponseResource(reply, options),
      error => error instanceof ResponseStreamProtocolError && error.response_id === 'r', change);
  }
});

test('followup requires original kind caller and arguments even on recovery', async () => {
  const { reply, options } = dispatchCase();
  const [child] = reply.output;
  const custom = { ...child, type:'custom_tool_call', input:'{}' };
  delete custom.arguments;
  for (const status of ['completed','incomplete','failed','cancelled']) {
    for (const changed of [{...child, arguments:'{"extra":1}'}, {...child, name:'other'},
      {...child, namespace:'other'}, {...child, async:true}, custom]) {
      const bad = { ...reply, output:[changed], status };
      assert.throws(() => readResponseResource(bad, options), ResponseStreamProtocolError);
      const cursor = new ResponseStreamCursor('r', 0);
      await assert.rejects(readResponseTerminal([], {...options, cursor, retrieveStored:() => bad}),
        ResponseStreamProtocolError);
      assert.equal(cursor.terminal, false);
      assert.equal(cursor.sequence_number, 0);
    }
  }
});

test('cursor pins original dispatch without storing local records', async () => {
  const { reply, options } = dispatchCase();
  const live = new ResponseStreamCursor('r');
  const frames = ['created','in_progress'].map((name, sequence_number) => ({
    type:'response.'+name, sequence_number, response:{...reply, status:'in_progress', output:[]} }));
  await assert.rejects(readResponseTerminal(frames, {...options, cursor:live}), /before a terminal/);
  assert.equal(live.sequence_number, 1);
  const token = live.checkpoint(auth);
  assert.equal(token.includes('seal'), false);
  const cursor = ResponseStreamCursor.fromCheckpoint(token, {...auth, responseId:'r'});
  const [proof] = options.toolHistory.program_dispatches;
  proof.request.input = 'different';
  await assert.rejects(readResponseTerminal([], {...options, cursor, retrieveStored:() => reply}), /changed on resume/);
  assert.equal(cursor.sequence_number, 1);
  proof.request.input = 'go';
  assert.equal(await readResponseTerminal([], {...options, cursor, retrieveStored:() => reply}), reply);
});

test('one ended sibling in the same original does not revoke an open program', () => {
  const { reply, options } = dispatchCase();
  const { child, program, result } = programFixture();
  const history = options.toolHistory, [proof] = history.program_dispatches;
  for (const row of [proof.request, proof.response]) {
    row.parallel_tool_calls = true;
    row.tools[1].async = true;
  }
  reply.output[0].async = true;
  const other = { ...program, id:'p3', call_id:'other', fingerprint:'second' };
  const caller = { type:'program', caller_id:'other' };
  proof.response.output.unshift(other, { ...child, id:'first-child', call_id:'other-read', caller });
  for (const row of proof.response.output) if (row.type==='function_call') row.async = true;
  const receipt = { type:'function_call_output', call_id:'other-read', output:'true', caller };
  const items = history.inherited.items = structuredClone(proof.response.output);
  items.push(receipt, { ...result, id:'p4', call_id:'other' });
  const values = new Map([['n','true']]);
  assert.deepEqual(responseToolOutputs(reply, values, options)[0].caller, child.caller);
  for (const patch of [{ caller }, { arguments:'{"changed":true}' }]) {
    const bad = { ...reply, output:[{ ...reply.output[0], ...patch }] };
    assert.throws(() => responseToolOutputs(bad, values, options), ResponseStreamProtocolError);
  }
  for (const [row, key, wrong] of [[items[0],'fingerprint','wrong'], [items[1],'arguments','{ }'],
    [receipt,'output','5']]) {
    const old = row[key];
    row[key] = wrong;
    assert.throws(() => responseToolOutputs(reply, values, options), ResponseStreamProtocolError);
    row[key] = old;
  }
  items.push(options.request.input.pop(), result);
  assert.throws(() => readResponseResource({ ...reply, output:[] }, options), /original program dispatch/);
});

test('program originals keep exact local page numbers out of the wire', () => {
  const { reply, options } = dispatchCase();
  const [proof] = options.toolHistory.program_dispatches;
  proof.request.previous_response_id = proof.response.previous_response_id = 'earlier';
  const exact = JSON.rawJSON('0.70000000000000001');
  const tool = { type:'file_search', vector_store_ids:['vs_a'], ranking_options:{score_threshold:exact} };
  const items = [{ type:'additional_tools', id:'added', role:'developer', tools:[tool] }];
  proof.tool_history = { inherited:{ previous_response_id:'earlier', items } };
  const values = new Map([['n','true']]);
  assert.equal(responseToolOutputs(reply, values, options)[0].output, 'true');
  for (const record of [proof.request, proof.response]) {
    record.local = exact;
    assert.throws(() => responseToolOutputs(reply, values, options), /original program dispatch/);
    delete record.local;
  }
  for (const bad of ['true','"0.7"','1e999']) {
    tool.ranking_options.score_threshold = JSON.rawJSON(bad);
    assert.throws(() => responseToolOutputs(reply, values, options), /original program dispatch/);
  }
});

test('check programs that finished in the original dispatch against history', () => {
  const { reply, options } = dispatchCase();
  const { program, result } = programFixture();
  const history = options.toolHistory, [proof] = history.program_dispatches;
  for (const row of [proof.request, proof.response]) row.parallel_tool_calls = true;
  const start = { ...program, id:'pa', call_id:'other', fingerprint:'second' };
  const end = { ...result, id:'pb', call_id:'other' };
  proof.response.output.unshift(start, end);
  history.inherited.items = structuredClone(proof.response.output);
  const values = new Map([['n','true']]);
  assert.equal(responseToolOutputs(reply, values, options)[0].output, 'true');
  for (const prefix of [[], [start], [{...start,fingerprint:'changed'}, end],
    [start, {...end,result:'other'}], [start, {...end,status:'incomplete'}]]) {
    history.inherited.items = prefix.concat(proof.response.output.slice(2));
    assert.throws(() => responseToolOutputs(reply, values, options), /original program dispatch/);
  }
});

test('replay rejects invalid explicit ID before SDK access', async () => {
  const client = {get responses() { assert.fail('unexpected responses call'); },
    get beta() { assert.fail('unexpected beta call'); }};
  for (const beta of [false, true]) {
    for (const stream of [false, true]) {
      for (const responseId of ['', 'resp_', 'resp_bad/id', 'resp_id\n', 'resp_'+'a'.repeat(124), false, 0, []]) {
        await assert.rejects(recoverStoredResponse(client, {input:'go', stream}, {...lookup, beta, responseId}),
          e => e instanceof ResponseStreamProtocolError && /stored response ID/.test(e.message) &&
            e.response_id == null);
      }
    }
  }
});

test('check lookup target before GET or key replay', async () => {
  for (const beta of [false, true]) {
    for (const mode of ['get', 'known', 'unknown']) {
      for (const change of ['previous', 'origin', 'proof', 'result', 'approval']) {
        if (mode === 'unknown' && ['previous', 'origin'].includes(change)) continue;
        const {options:{request, toolHistory}} = dispatchCase();
        const params = {responseId:mode === 'unknown' ? undefined : 'resp_current', beta, toolHistory};
        request.store = true;
        const [proof] = toolHistory.program_dispatches;
        proof.response_id = proof.response.id = 'resp_original';
        if (change === 'previous')
          request.previous_response_id = toolHistory.inherited.previous_response_id = params.responseId;
        if (change === 'origin') params.responseId = 'resp_original';
        if (change === 'proof') proof.response_id = 'other';
        if (change === 'result') request.input[0].output = '1';
        if (change === 'approval') {
          delete params.toolHistory;
          params.mcpApprovalRequests = [{type:'mcp_approval_request', id:'a', server_label:'docs',
            name:'read', arguments:'{}'}];
        }
        const call = mode === 'get' ? retrieveStoredResponse : recoverStoredResponse;
        if (mode !== 'get') Object.assign(params, lookup);
        const frozen = structuredClone({request, params});
        const client = { get responses() { assert.fail('unexpected responses call'); },
          get beta() { assert.fail('unexpected beta call'); } };
        await assert.rejects(call(client, request, params),
          e => e instanceof ResponseStreamProtocolError && (e.response_id ?? undefined) === params.responseId);
        assert.deepEqual({request, params}, frozen);
      }
    }
  }
});

test('cancel resolves supplied history before selecting the SDK endpoint', async () => {
  for (const beta of [false, true]) {
    for (const edit of ['parent', 'result', 'proof', 'reference', 'approval', 'schema', 'mode']) {
      const { options } = dispatchCase();
      const { request, toolHistory } = options;
      const params = { responseId:'resp_current', beta, toolHistory };
      Object.assign(request, { background:true, store:true });
      if (edit === 'parent') toolHistory.inherited.previous_response_id = 'other';
      if (edit === 'result') request.input[0].output = '1';
      if (edit === 'proof') toolHistory.program_dispatches[0].response_id = 'wrong';
      if (edit === 'reference') request.input = [{type:'item_reference', id:'missing'}];
      if (edit === 'schema') request.text = {
        format:{type:'json_schema', name:'example', schema:{$ref:'#/$defs/missing'}} };
      if (edit === 'mode') request.moderation = {policy:{output:{mode:'wrong'}}};
      if (edit === 'approval') {
        delete params.toolHistory;
        params.mcpApprovalRequests = [{type:'mcp_approval_request', id:'a', server_label:'docs',
          name:'read', arguments:'{}'}];
      }
      const frozen = structuredClone({request, params});
      const client = { get responses() { assert.fail('unexpected responses call'); },
        get beta() { assert.fail('unexpected beta call'); } };
      await assert.rejects(cancelBackgroundResponse(client, request, params),
        e => e instanceof ResponseStreamProtocolError && e.response_id === 'resp_current');
      assert.deepEqual({request, params}, frozen);
    }
  }
});

test('cancel uses one frozen copy and still checks the reply', async () => {
  for (const bad of [false,true]) {
    const { reply, options:{request, toolHistory} } = dispatchCase();
    Object.assign(request, {background:true, store:true});
    Object.assign(reply, {id:'resp_current', background:true, store:true, metadata:{}});
    if (bad) reply.output[0].arguments = '{"extra":true}';
    let sent = 0;
    const client = {responses:{cancel:async id => {
      assert.equal(id, 'resp_current');
      sent++;
      toolHistory.program_dispatches.length = 0;
      return reply;
    }}};
    const pending = cancelBackgroundResponse(client, request, {responseId:reply.id, toolHistory});
    if (bad) await assert.rejects(pending, /Function arguments/);
    else assert.equal(await pending, reply);
    assert.equal(sent, 1);
  }
});

test('distinct program slots travel together with direct and custom results', () => {
  const { reply, options } = dispatchCase();
  const history = options.toolHistory;
  const { request, program, response, child } = programFixture();
  const tool = {type:'custom', name:'read', allowed_callers:['programmatic']};
  const another = {...program, id:'p3', call_id:'second', fingerprint:'other'};
  const call = {type:'custom_tool_call', id:'custom', call_id:'custom', name:'read', input:'path',
    caller:{type:'program', caller_id:'second'}};
  const tools = [request.tools[0], tool];
  const other = {request:{input:'go', tools, previous_response_id:'older'},
    response:{...response, id:'more', previous_response_id:'older', tools, output:[another, call]},
    response_id:'more', tool_history:{inherited:{previous_response_id:'older', items:[]}}};
  history.program_dispatches.push(other);
  history.inherited.items.push(another, call);
  options.request.input.push({type:'custom_tool_call_output', call_id:'custom', caller:call.caller, output:'ok'});
  options.request.tools[0].allowed_callers = ['direct'];
  const direct = {...child, id:'direct', call_id:'direct', caller:null};
  reply.output.push({...call, id:'again', call_id:'again'}, direct);
  const values = new Map([['n','false'],['again','ok'],['direct','5']]);
  const rows = responseToolOutputs(reply, values, options);
  assert.deepEqual(rows.map(t => t.call_id), ['n','again','direct']);
  assert.equal(rows[1].type, 'custom_tool_call_output');
  assert.equal(Object.hasOwn(rows[2], 'caller'), false);
  assert.throws(() => responseToolOutputs(reply, new Map(values).set('direct','true'), options),
    ResponseStreamProtocolError);
  history.program_dispatches.pop();
  assert.throws(() => responseClientCalls(reply, options), ResponseStreamProtocolError);
});

test('duplicate slots do not authorize a program continuation', () => {
  const { reply, options } = dispatchCase();
  const [proof] = options.toolHistory.program_dispatches;
  for (const row of [proof.request, proof.response]) row.tools.push(structuredClone(row.tools.at(-1)));
  assert.throws(() => responseClientCalls(reply, options), ResponseStreamProtocolError);
});

test('a deferred slot cannot replace an initial program schema', () => {
  for (const type of ['function','custom']) {
    const { reply, options } = dispatchCase();
    const [proof] = options.toolHistory.program_dispatches;
    for (const row of [proof.request, proof.response]) {
      const extra = { type, name:'read', defer_loading:true, allowed_callers:['programmatic'] };
      if (type === 'function') Object.assign(extra, { parameters:{type:'object'}, output_schema:{type:'integer'} });
      row.tools.push(extra);
    }
    const value = type === 'function' ? '1' : 'true';
    options.request.input[0].output = value;
    assert.throws(() => responseToolOutputs(reply, new Map([['n',value]]), options), /original program response/);
    for (const row of [proof.request, proof.response]) {
      row.tools.push({type:'namespace', name:'other', tools:[row.tools.pop()]});
    }
    options.request.input[0].output = 'true';
    assert.equal(responseToolOutputs(reply, new Map([['n','false']]), options)[0].output, 'false');
  }
});

test('HTTP previous ID requires a stored tool parent', () => {
  const { reply, options } = dispatchCase();
  const values = new Map([['n','true']]);
  const input = responseToolOutputs(reply, values, options);
  const body = {previous_response_id:reply.id, input};
  for (const row of [reply, options.request]) {
    row.store = false;
    assert.throws(() => verifiedResponseToolSubmission(reply, values, body, options), ResponseStreamProtocolError);
    delete row.store;
  }
  assert.deepEqual(verifiedResponseToolSubmission(reply, values, body, options), body);
});

test('explicit program history without a stored parent', () => {
  const { reply, options } = dispatchCase();
  const { request, toolHistory } = options;
  for (const row of [request, reply]) {
    delete row.previous_response_id;
    row.store = false;
  }
  const [proof] = toolHistory.program_dispatches;
  proof.request.store = proof.response.store = false;
  request.input = [...toolHistory.inherited.items, ...request.input];
  delete toolHistory.inherited;
  assert.deepEqual(responseClientCalls(reply, options), reply.output);
  assert.deepEqual(responseToolOutputs(reply, new Map([['n','false']]), options)[0].caller, reply.output[0].caller);
  assert.throws(() => responseToolOutputs(reply, new Map([['n','1']]), options), ResponseStreamProtocolError);
  request.input[0].code = 'different';
  assert.throws(() => responseClientCalls(reply, options), ResponseStreamProtocolError);
});

test('program output checks prepared frames while keeping literal text intact', () => {
  const { request, response, result } = programFixture();
  const prefix = 'q4t_program_content_v1\n';
  const png = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAA' +
    'CQd1PeAAAADElEQVR4nGPYoiECAAKEAPFkHeRLAAAAAElFTkSuQmCC';
  const video = { type: 'input_video_frames', video_frames: [png, png], video_timestamps: [0, 86400] };
  const text = { type: 'input_text', text: prefix + '{}' };
  const image = { type: 'input_image', image_url: png, detail: 'original' };
  for (const parts of [[text, video, image], Array(256).fill(text)]) {
    result.result = prefix + JSON.stringify(parts);
    assert.equal(readResponseResource(response, { request }), response);
  }
  for (const times of [[false, 1], [1, 1], [-1, 0], [0], [1, 86401], [1, '2']]) {
    result.result = prefix + JSON.stringify([{ ...video, video_timestamps: times }]);
    assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
  }
  result.result = prefix + JSON.stringify([video]).replace('86400', '1e-999');
  assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
});

test('bad program media blocks tool dispatch and leaves a corrected terminal replayable', async () => {
  const { request, response, result, child } = programFixture();
  request.tools.push({ type: 'function', name: 'read' });
  response.output.push({ ...child, caller: null });
  result.result = 'q4t_program_content_v1\n[{"type":"input_file","file_id":"f"}]';
  assert.throws(() => responseClientCalls(response, { request }), /program media/);
  response.output.pop();
  const cursor = new ResponseStreamCursor('r', 4);
  const terminal = { type: 'response.completed', sequence_number: 5, response };
  await assert.rejects(readResponseTerminal([terminal], { cursor, request }), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 4);
  result.result = 'literal q4t_program_content_v1\n{}';
  assert.equal(await readResponseTerminal([terminal], { cursor, request }), response);
  assert.equal(cursor.sequence_number, 5);
});

test('program contracts differ from direct and prior declarations', () => {
  const { program, result, child, request, response } = programFixture();
  const tool = { type: 'function', name: 'read', allowed_callers: ['programmatic', 'direct'],
    strict: false, parameters: { required: ['path'] } };
  request.tools.push(tool);
  response.output = [program, child];
  assert.throws(() => readResponseResource(response, { request }), /differ from declaration/);
  const direct = { ...child, caller: null };
  response.output = [direct];
  // The strict program adapter also constrains direct arguments.
  assert.throws(() => readResponseResource(response, { request }), /differ from declaration/);
  assert.equal(readResponseResource(response, { request: { ...request, tools: [tool] } }), response);
  response.output = [program, result, direct];
  const exhausted = { ...request, max_tool_calls: 1, tool_choice: 'required' };
  assert.equal(readResponseResource(response, { request: exhausted }), response);
  for (const change of [{ max_tool_calls: 2 }, { parallel_tool_calls: false }]) {
    assert.throws(() => readResponseResource(response, { request: { ...exhausted, ...change } }),
      /differ from declaration/);
  }
  response.output = [direct];
  tool.strict = true;
  delete tool.parameters;
  direct.arguments = '{"unexpected":1}';
  assert.throws(() => readResponseResource(response, { request }), /differ from declaration/);
  request.input = [program];
  child.arguments = '{"old":1}';
  response.output = [child];
  assert.equal(readResponseResource(response, { request }), response);
  child.arguments = '[]';
  assert.throws(() => readResponseResource(response, { request }), /arguments JSON/);
});

test('cancelled program rejects a changed snapshot', async () => {
  const { program, request, response } = programFixture();
  const saved = {...response, status: 'cancelled'};
  for (const phase of ['added', 'done']) {
    const frame = {type: 'response.output_item.' + phase, sequence_number: 1, output_index: 0, item: {...program}};
    const cursor = new ResponseStreamCursor('r', 0);
    const opts = {cursor, request, retrieveStored: () => saved};
    assert.equal(await readResponseTerminal([frame], opts), saved);
    frame.item.fingerprint = 'changed';
    await assert.rejects(readResponseTerminal([frame], opts), ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number, 0);
  }
});

test('program snapshots hold the cursor until a successful retry', async () => {
  const { program, result, request, response } = programFixture();
  const cursor = new ResponseStreamCursor('r', 0);
  const first = { type: 'response.output_item.added', sequence_number: 1, output_index: 0, item: { ...program } };
  async function* prefix() {
    yield first;
    first.item.fingerprint = program.fingerprint = 'changed';
  }
  await assert.rejects(readResponseTerminal(prefix(), { cursor, request, retrieveStored: () => response }),
    error => error instanceof ResponseStreamProtocolError && !error.message.includes('changed'));
  assert.equal(cursor.sequence_number, 0);
  const events = [first, { ...first, type: 'response.output_item.done', sequence_number: 2 },
    { type: 'response.output_item.added', sequence_number: 3, output_index: 1, item: result },
    { type: 'response.output_item.done', sequence_number: 4, output_index: 1, item: result },
    { type: 'response.completed', sequence_number: 5, response }];
  assert.equal(await readResponseTerminal(events, { cursor, request }), response);
  assert.equal(cursor.sequence_number, 5);
});

test('program feedback keeps global namespace and completed status', () => {
  const {program, child, result, request, response} = programFixture();
  request.tools.push({type:'function',name:'read',allowed_callers:['programmatic']});
  const parent = {...response,output:[program,child]};
  const options = {request,responseId:'r'}, results = new Map([['c','42']]);
  const toolHistory = {inherited:{previous_response_id:'r',items:parent.output}};
  const after = {...response,id:'resp_after',previous_response_id:'r',output:[result]};
  const item = {type:'function_call_output',call_id:'c',name:'read',namespace:'',caller:child.caller,output:'42'};
  const check = value => {
    const body = {input:[value],previous_response_id:'r'};
    const saved = verifiedResponseToolSubmission(parent,results,body,options);
    assert.deepEqual(saved,body);
    return saved;
  };
  for (const value of [item,{...item,status:null},{...item,status:'completed'}]) {
    assert.equal(readResponseResource(after,{request:check(value),toolHistory}),after);
  }
  for (const value of [{...item,namespace:'other'},{...item,status:'in_progress'},{...item,status:'incomplete'}]) {
    assert.throws(() => check(value),ResponseStreamProtocolError);
    const body = {input:[value],previous_response_id:'r'};
    assert.throws(() => readResponseResource(after,{request:body,toolHistory}),ResponseStreamProtocolError);
  }
  request.conversation = parent.conversation = {id:'conv_x'};
  for (const status of ['in_progress','incomplete']) {
    const body = {items:[{...item,status}]};
    assert.deepEqual(verifiedResponseToolSubmission(parent,results,body,{...options,conversationId:'conv_x',
      toolHistory:{inherited:{conversation:'conv_x',items:[]}}}), body);
  }
});

test('visible history allows only live program children', () => {
  const { program, result, child, response } = programFixture();
  const request = { input: [program], tools: [], tool_choice: 'none' };
  response.output = [child];
  assert.equal(readResponseResource(response, { request }), response);
  for (const output of [[result, child], [program], [{ ...child, caller: null }]]) {
    assert.throws(() => readResponseResource({ ...response, output }, { request }), ResponseStreamProtocolError);
  }
  request.previous_response_id = 'prior';
  response.previous_response_id = 'prior';
  request.input.push(result);
  assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
});

test('invalid program history fails before advancing or retrieving', async () => {
  const { program, result } = programFixture();
  const cursor = new ResponseStreamCursor('r', 1);
  async function* fail() { assert.fail('advanced a stream with invalid history'); }
  for (const input of [[result], [program, program], [{ ...program, fingerprint: '' }], [program, result, result]]) {
    await assert.rejects(readResponseTerminal(fail(), { request: { input }, cursor,
      retrieveStored: () => assert.fail('unexpected lookup') }), ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number, 1);
  }
});

test('program limits count UTF-8 bytes and preserve diagnostic outputs', () => {
  const { program, result, request, response } = programFixture();
  for (const code of ['', '字'.repeat(21845) + 'a']) {
    program.code = code;
    assert.equal(readResponseResource(response, { request }), response);
  }
  for (const code of ['bad\0', '字'.repeat(21846), null]) {
    program.code = code;
    assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
  }
  program.code = 'text(42)';
  result.result = '';
  result.status = 'incomplete';
  assert.equal(readResponseResource(response, { request }), response);
  result.result = null;
  assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
  const { child } = programFixture();
  child.caller.caller_id = 'x'.repeat(257);
  for (const item of [{ type: 'program', call_id: 'p' }, child]) {
    assert.throws(() => readResponseResource({ ...response, output: [item], previous_response_id: 'prior' },
      { request: { previous_response_id: 'prior', input: 'go' } }), ResponseStreamProtocolError);
  }
});

test('inherited programs bind caller IDs through interruption without a new declaration', () => {
  const { program, result, child, request, response } = programFixture();
  request.tools.push({ type:'function', name:'read', allowed_callers:['programmatic'] });
  for (const key of ['previous_response_id', 'conversation']) {
    const suffix = { [key]:key==='conversation'?{ id:'prior' }:'prior' };
    const inherited = { [key]:'prior', items:[] };
    const options = { request:{ ...request,[key]:'prior' }, toolHistory:{ inherited } };
    for (const status of ['completed','failed','incomplete','cancelled']) {
      const read = (items, output) => {
        inherited.items = items;
        const reply = { ...response,...suffix,status,output };
        assert.equal(readResponseResource(reply,options),reply);
      };
      for (const item of [result,child]) {
        const reply = { ...response,...suffix,status,output:[item] };
        assert.equal(readResponseResource(reply,{request:options.request}),reply);
        read([program],[item]);
        read([],[program,item]);
        const ended = { ...result,id:'another' };
        for (const [prior,output] of [[[],[item]],[[program,ended],[item]],
          [[],[item,program]],[[program],[ended,item]]]) {
          assert.throws(()=>read(prior,output),/program/);
        }
      }
      assert.throws(()=>read([program],[child,result]),/before child/);
      read([program],[child,{...result,status:'incomplete'}]);
      inherited.items = [];
      assert.throws(() => readResponseResource({ ...response,...suffix,status },
        { ...options,request:{ ...options.request,tools:[] } }),/Unexpected new program/);
    }
    inherited.items = [program];
    const reply = { ...response,...suffix,output:[child] };
    options.request = { ...options.request,tools:[],tool_choice:'none' };
    assert.deepEqual(responseClientCalls(reply,options),[child]);
  }
});

test('inherited programs pair prior client dispatch and result', () => {
  const { program, result, child, response } = programFixture();
  const other = { ...program,id:'other',call_id:'other' };
  const inherited = { previous_response_id:'prior', items:[program,child,other] };
  const returned = { type:'function_call_output',call_id:'c',caller:child.caller,output:'42' };
  const reply = { ...response,previous_response_id:'prior',output:[result] };
  const read = input => {
    const request = { previous_response_id:'prior',input };
    assert.equal(readResponseResource(reply,{request,toolHistory:{inherited}}),reply);
  };
  read([returned]);
  for (const input of [[],[returned,returned],[{...returned,call_id:'missing'}],
    [{...returned,caller:null}],[{...returned,type:'custom_tool_call_output'}],
    [{...returned,caller:{type:'program',caller_id:'other'}}]]) {
    assert.throws(()=>read(input),/child/);
  }
  inherited.items = [program,child,result];
  assert.throws(()=>read([returned]),/before child/);
  inherited.items = [child,program];
  assert.throws(()=>read([returned]),/program/);
});

test('implicit program results require one open child at the submitted position', () => {
  const {program,result,child,response} = programFixture();
  const items = [program,child], inherited = {previous_response_id:'prior',items};
  const reply = {...response,previous_response_id:'prior',output:[result]};
  const out = {type:'function_call_output',caller:child.caller,output:'42'};
  const read = (...input) => {
    const request = {previous_response_id:'prior',input};
    assert.equal(readResponseResource(reply,{request,toolHistory:{inherited}}),reply);
  };
  read(out);
  read({...out,call_id:null,name:'read',namespace:''});
  assert.equal(Object.hasOwn(out,'call_id'),false);
  const direct = {...child,id:'direct',caller:{type:'direct'}};
  const {arguments:input,...other} = direct;
  for (const prior of [direct,{...other,type:'custom_tool_call',input}]) {
    items.unshift(prior);
    assert.throws(() => read(out),ResponseStreamProtocolError);
    items.shift();
  }
  items.unshift({...direct,call_id:'distinct'});
  read(out);
  items.shift();
  for (const change of [{id:'stored'},{call_id:''},{name:'other'},{namespace:'else'},
    {caller:{type:'program',caller_id:'another'}}]) {
    assert.throws(() => read({...out,...change}),ResponseStreamProtocolError);
  }
  items.push({...child,id:'f2',call_id:'next'});
  const explicit = {...out,call_id:'next'};
  assert.throws(() => read(out,explicit),ResponseStreamProtocolError);
  read(explicit,out);
  items[2] = out;
  assert.throws(() => read(),ResponseStreamProtocolError);
  items[2] = result;
  assert.throws(() => read(out),ResponseStreamProtocolError);
});

test('an unknown inherited program never commits a cursor', async () => {
  const { program, result, response } = programFixture();
  const request = { previous_response_id:'prior',input:'go' };
  const toolHistory = { inherited:{previous_response_id:'prior',items:[program]} };
  for (const status of ['completed','failed','incomplete']) {
    const cursor = new ResponseStreamCursor('r',2);
    const reply = { ...response,previous_response_id:'prior',status,output:[{...result,call_id:'other'}] };
    const terminal = { type:'response.'+status,sequence_number:3,response:reply };
    for (const events of [[],[terminal]]) {
      await assert.rejects(readResponseTerminal(events,{cursor,request,toolHistory,retrieveStored:()=>reply}),/program/);
      assert.equal(cursor.sequence_number,2);
      assert.equal(cursor.terminal,false);
    }
    reply.output = [result];
    assert.equal(await readResponseTerminal([terminal],{cursor,request,toolHistory}),reply);
    assert.equal(cursor.terminal,true);
  }
});

test('ended programs are not dispatch sources', () => {
  const { program,result,child,response } = programFixture();
  const owner = { ...program,id:'other',call_id:'other' };
  const live = { ...child,id:'live',call_id:'live',caller:{type:'program',caller_id:'other'} };
  const direct = { ...child,id:'direct',call_id:'direct',caller:null };
  const request = { previous_response_id:'prior',input:'go',
    tools:[{type:'function',name:'read',allowed_callers:['direct','programmatic']}] };
  const toolHistory = { inherited:{previous_response_id:'prior',items:[program,owner]} };
  const reply = { ...response,previous_response_id:'prior',output:[child,live,{...result,status:'incomplete'},direct] };
  assert.deepEqual(responseClientCalls(reply,{request,toolHistory}),[live,direct]);
  assert.equal(reply.output.length,4);
});

test('program settlement needs the original identity, status and output', () => {
  const { program,child,result,request,response } = programFixture();
  const returned = { type:'function_call_output',id:'paid',call_id:'c',caller:child.caller,output:'42',status:'completed' };
  const inherited = { previous_response_id:'prior',items:[program,child] };
  const read = (output,input) => {
    const reply = { ...response,previous_response_id:'prior',output };
    const options = { request:{...request,previous_response_id:'prior',input},toolHistory:{inherited} };
    assert.equal(readResponseResource(reply,options),reply);
  };
  for (const change of [{status:'incomplete'},{name:'other'},{namespace:'other'},{output:null},{output:[null]}]) {
    assert.throws(()=>read([result],[{...returned,...change}]),/child result/);
  }
  const missing = { ...returned };
  delete missing.output;
  assert.throws(()=>read([result],[missing]),/child result/);
  assert.throws(()=>read([{...program,id:'new',call_id:'c'}],[returned]),/Duplicate program/);
  const projected = { ...returned };
  delete projected.call_id;
  read([projected,result],[returned]);
  inherited.items = [];
  assert.throws(()=>read([projected],'go'),/historical tool result/);
  inherited.items = [program,{...child,call_id:'parent'}];
  assert.throws(()=>read([result],'go'),/reuses program ID/);
});

test('local shell remains a program child until its client result', () => {
  const { program,child,result,request,response } = programFixture();
  const command = { type:'shell_call',id:'sh',call_id:'local',status:'completed',caller:child.caller,
    action:{commands:['pwd']},environment:{type:'local'} };
  const receipt = { type:'shell_call_output',call_id:'local',caller:command.caller,status:'completed',
    output:[{stdout:'/',stderr:'',outcome:{type:'exit',exit_code:0}}] };
  request.tools.push({type:'shell',environment:{type:'local'},allowed_callers:['programmatic']});
  for (const [input,output] of [[[],[program,command,result]],[[program,command],[result]],[[program,command,result],[]]]) {
    assert.throws(()=>readResponseResource({...response,output},{request:{...request,input}}),/before child/);
  }
  const reply = {...response,output:[result]};
  request.input = [program,command,receipt];
  assert.equal(readResponseResource(reply,{request}),reply);
});

test('local shell program receipts use the input contract', () => {
  const { program, child, result, request, response } = programFixture();
  const command = { type:'shell_call', id:'sh', call_id:'local', status:'completed', caller:child.caller,
    action:{ commands:['pwd'] }, environment:{ type:'local' } };
  const receipt = { type:'shell_call_output', call_id:'local', caller:child.caller };
  const reply = { ...response, output:[result] };
  const row = { stdout:'x'.repeat(65537), stderr:'', outcome:{ type:'exit', exit_code:-1 } };
  for (const fields of [{}, {status:'completed'}, {status:'incomplete'}]) {
    const read = output => readResponseResource(reply, {
      request:{ ...request, input:[program, command, {...receipt, output, ...fields}] } });
    for (const output of [[], [row], [{...row, outcome:{type:'exit', exit_code:512}}],
      [{...row, outcome:{type:'exit', exit_code:1.25}}]]) {
      assert.equal(read(output), reply);
    }
    for (const output of [null, [{...row, more:true}], [{...row, created_by:'x'}],
      [{...row, outcome:{type:'exit', exit_code:'1'}}]]) {
      assert.throws(() => read(output), ResponseStreamProtocolError);
    }
  }
});

test('interrupted program IDs remain reserved', async () => {
  const { program, child, request, response } = programFixture();
  const owner = { ...program, id:'other', call_id:'other' };
  const caller = { type:'program', caller_id:'other' };
  const moved = { ...child, id:'moved', caller };
  const patch = { type:'apply_patch_call', id:'patch', call_id:'c', caller, status:'completed',
    operation:{ type:'delete_file', path:'a' } };
  const custom = { type:'custom_tool_call', name:'read', id:'custom', call_id:'c', input:'a', caller };
  const options = { request:{ ...request, previous_response_id:'prior' },
    toolHistory:{ inherited:{ previous_response_id:'prior', items:[program, child, owner] } } };
  for (const status of ['failed', 'incomplete', 'cancelled']) {
    const reply = (...output) => ({ ...response, previous_response_id:'prior', status, output });
    const fresh = { ...moved, call_id:'new' };
    const good = reply(fresh);
    assert.equal(readResponseResource(good, options), good);
    for (const item of [moved, patch, custom]) {
      for (const output of [[item], [{...item, call_id:'other'}], [fresh, {...item, call_id:'new', id:'dup'}]]) {
        assert.throws(() => readResponseResource(reply(...output), options), ResponseStreamProtocolError);
      }
      const cursor = new ResponseStreamCursor('r', 0);
      await assert.rejects(readResponseTerminal([], { ...options, cursor, retrieveStored:() => reply(item) }),
        ResponseStreamProtocolError);
      assert.equal(cursor.terminal, false);
      assert.equal(cursor.sequence_number, 0);
    }
  }
});

test('new program-only MCP needs a possible parent', () => {
  const { program, result, response } = programFixture();
  const server = { type:'mcp', server_label:'docs', allowed_callers:['programmatic'], require_approval:'never' };
  const request = { input:'go', previous_response_id:'prior', max_tool_calls:2, tools:[server] };
  const listing = { type:'mcp_list_tools', id:'l', server_label:'docs',
    tools:[{ name:'read', input_schema:{ type:'object' } }] };
  const call = { type:'mcp_call', id:'mcp_p_'+'a'.repeat(56), status:'completed', server_label:'docs',
    name:'read', arguments:'{}', output:'record' };
  const toolHistory = { inherited:{ previous_response_id:'prior', items:[program] } };
  for (const status of ['completed', 'failed', 'incomplete', 'cancelled']) {
    const reply = { ...response, previous_response_id:'prior', status, output:[listing, call] };
    assert.equal(readResponseResource(reply, {request}), reply);
    assert.equal(readResponseResource(reply, {request, toolHistory}), reply);
    for (const items of [[], [program, result]]) {
      const stale = { inherited:{ previous_response_id:'prior', items } };
      assert.throws(() => readResponseResource(reply, {request, toolHistory:stale}), /MCP selector/);
    }
  }
});

test('ended program child does not replace a structured answer', () => {
  const { program, child, result, request, response } = programFixture();
  const options = { request:{ ...request, input:[program], text:{ format:{ type:'json_object' } } } };
  const reply = { ...response, output:[child, {...result, status:'incomplete'}] };
  const answer = { type:'message', id:'msg', role:'assistant', status:'completed',
    content:[{ type:'output_text', text:'{}', annotations:[] }] };
  assert.equal(responseStructuredText({...reply, output:[...reply.output, answer]}, options), '{}');
  assert.throws(() => responseStructuredText(reply, options), /Missing or ambiguous structured/);
  assert.equal(responseStructuredText({...reply, output:[child]}, options), null);
  assert.throws(() => responseStructuredText({...reply, output:[child, answer]}, options), /conflicts with client action/);
});

test('inherited program authority and patch snapshots survive interruption', async () => {
  const { program,child,result,request,response } = programFixture();
  const inherited = { previous_response_id:'prior',items:[] };
  const options = { request:{...request,previous_response_id:'prior'},toolHistory:{inherited} };
  const patch = { type:'apply_patch_call',id:'patch',call_id:'patch',caller:child.caller,
    operation:{type:'delete_file',path:'a'},status:'completed' };
  const code = { type:'code_interpreter_call',id:'ci_p_'+'a'.repeat(56),code:'pass',
    status:'completed',container_id:'box',outputs:null };
  for (const status of ['completed','failed','incomplete','cancelled']) {
    const reply = output => ({ ...response,previous_response_id:'prior',status,output });
    inherited.items = [];
    assert.throws(()=>readResponseResource(reply([program,patch]),options),/action conflicts/);
    for (const items of [[],[program,result]]) {
      inherited.items = items;
      assert.throws(()=>readResponseResource(reply([code]),options),/Hosted call/);
    }
    inherited.items = [program];
    for (const changed of [{...patch,caller:{type:'program',caller_id:'unknown'}},
      {...patch,operation:{type:'delete_file',path:'other'}}]) {
      const frames = [{type:'response.output_item.added',sequence_number:1,output_index:0,item:changed},
        {type:'response.output_item.done',sequence_number:2,output_index:0,item:patch}];
      const cursor = new ResponseStreamCursor('r',0);
      for (const count of [1,2]) {
        await assert.rejects(readResponseTerminal(frames.slice(0,count),{
          ...options,cursor,retrieveStored:()=>reply([patch])}),ResponseStreamProtocolError);
        assert.equal(cursor.sequence_number,0);
      }
      if (status!=='cancelled') {
        frames.push({type:'response.'+status,sequence_number:3,response:reply([patch])});
        await assert.rejects(readResponseTerminal(frames,{...options,cursor}),ResponseStreamProtocolError);
        assert.equal(cursor.terminal,false);
      }
    }
  }
});

test('program stream order survives recovery', async () => {
  const { request,response } = programFixture();
  const [parent,end] = response.output.map((item,output_index)=>['added','done'].map(
    phase=>({type:'response.output_item.'+phase,output_index,item})));
  const numbered = frames => frames.map((e,i)=>({...e,sequence_number:i+1}));
  for (const status of ['completed','incomplete','failed']) {
    const reply = { ...response,status };
    const terminal = { type:'response.'+status,response:reply };
    const cursor = new ResponseStreamCursor('r',0);
    for (const frames of [[...end,...parent],[...end,...parent,terminal]]) {
      await assert.rejects(readResponseTerminal(numbered(frames),{
        request,cursor,retrieveStored:()=>reply}),/out of order/);
      assert.equal(cursor.sequence_number,0);
    }
    assert.equal(await readResponseTerminal(numbered([...end,terminal]),{request,cursor}),reply);
    assert.equal(cursor.terminal,true);
  }
});

test('opaque history cannot reorder or reopen local program parents', () => {
  const { program, result, child, request, response } = programFixture();
  request.previous_response_id = 'prior';
  response.previous_response_id = 'prior';
  for (const output of [[child, program], [result, program], [result, child], [program, result, result]]) {
    assert.throws(() => readResponseResource({ ...response, output }, { request }), ResponseStreamProtocolError);
  }
});

function discoveryFixture() {
  const tool = { type: 'function', name: 'read', defer_loading: true };
  const request = { input: 'Find a document', tools: [{ type: 'tool_search' }, { ...tool }] };
  const call = { type: 'tool_search_call', id: 'ts_a', execution: 'server', call_id: null,
    status: 'completed', arguments: { paths: ['read'] } };
  const result = { type: 'tool_search_output', id: 'tso_a', execution: 'server',
    call_id: null, status: 'completed', tools: [tool] };
  const lookup = { type: 'function_call', id: 'fc_a', call_id: 'c', name: 'read', arguments: '{}' };
  const response = { object: 'response', id: 'r', status: 'completed', output: [call, result, lookup] };
  return { request, call, result, tool, lookup, response };
}

test('hosted agent names check completed search', () => {
  const {request,response,call,tool,lookup} = discoveryFixture();
  const name = 'multi_agent_list_agents';
  request.multi_agent = {enabled:true};
  request.tools[1].name = tool.name = lookup.name = name;
  call.arguments.paths = [name];
  assert.deepEqual(responseClientCalls({...response,output:[]},{request}),[]);
  assert.throws(() => responseClientCalls(response,{request}),/hosted agent tool/);
  const partial = {input:'read',previous_response_id:'resp_old',multi_agent:{enabled:true}};
  const prior = {...response,previous_response_id:'resp_old'};
  for (const output of [[lookup],response.output.slice(0,2),response.output])
    assert.throws(() => responseClientCalls({...prior,output},{request:partial}), ResponseStreamProtocolError);
  const custom = {type:'custom_tool_call',name,id:'t',call_id:'t',input:'read'};
  assert.throws(() => responseClientCalls({...prior,output:[custom]},{request:partial}), ResponseStreamProtocolError);
  for (const item of [{...lookup,namespace:'books'},{...lookup,name:name+'_local'},{...custom,namespace:'books'}])
    assert.deepEqual(responseClientCalls({...prior,output:[item]},{request:partial}),[item]);
  partial.multi_agent = null;
  assert.deepEqual(responseClientCalls({...prior,output:[lookup]},{request:partial}),[lookup]);
  request.multi_agent.enabled = false;
  assert.deepEqual(responseClientCalls(response,{request}),[lookup]);
});

test('hosted agent names after search budget', () => {
  const {request,response,call,tool,result} = discoveryFixture();
  const name = 'multi_agent_list_agents';
  const eager = Array.from({length:121}, (_,i) => ({type:'function',name:'local_'+i}));
  for (const [family,target,extra] of [['function','read',eager],['custom',name,[]],['function',name,[]]]) {
    const found = {...tool,type:family,name:target};
    const output = [{...call,arguments:{paths:[target]}},{...result,tools:[found]}];
    const resource = {...response,output};
    const body = {...request,tools:[...extra,request.tools[0],found],multi_agent:{enabled:true},max_tool_calls:2};
    assert.throws(() => readResponseResource(resource,{request:body}),/hosted agent tool|capacity/);
    if (family !== 'function' || target !== name) {
      const [first, receipt] = output, second = {...first,id:'ts_b'}, last = {...receipt,id:'tso_b'};
      const sequential = {...resource,output:[first,receipt,second,last]};
      const parallel = {...resource,output:[first,second,receipt,last]};
      assert.equal(readResponseResource(parallel,{request:body}),parallel);
      assert.throws(() => readResponseResource(sequential,{request:body}),/hosted agent tool|capacity/);
    }
    body.max_tool_calls = 1;
    if (family === 'function' && target === name) {
      assert.throws(() => readResponseResource(resource,{request:body}),/hosted agent tool/);
      continue;
    }
    assert.equal(readResponseResource(resource,{request:body}),resource);
    assert.throws(() => readResponseResource({...resource,output:[]},{request:{...body,input:output}}),
      /hosted agent tool|capacity/);
  }
});

test('the client tool search echo binds execution and parameters', () => {
  const tool = { type:'tool_search', execution:'client', parameters:{ type:'number', minimum:17 } };
  const request = { tools:[tool] };
  const resource = { ...discoveryFixture().response, output:[], tools:[structuredClone(tool)] };
  assert.equal(readResponseResource(resource, {request}), resource);
  for (const edit of [{execution:'server'}, {parameters:{type:'number', minimum:17.01}}]) {
    assert.throws(() => readResponseResource({ ...resource, tools:[{ ...tool, ...edit }] }, {request}),
      ResponseStreamProtocolError);
  }
});

test('interruption preserves the server discovery checkpoint', () => {
  const { request, call, result, tool, response } = discoveryFixture();
  const failed = { ...response, status: 'failed', error: { code: 'server_error', message: 'stopped' } };
  const read = (output, changes = {}) => {
    const resource = { ...failed, output }, options = { request: { ...request, ...changes } };
    if (changes.previous_response_id) resource.previous_response_id = changes.previous_response_id;
    assert.equal(readResponseResource(resource, options), resource);
    assert.deepEqual(responseClientCalls(resource, options), []);
  };
  read([call, result]);
  read([{ ...call, status: 'incomplete', arguments: {} }]);
  read([{ ...call, status: 'incomplete' }]);
  read([call, result], { previous_response_id: 'prior', tools: null });
  const altered = { ...result, tools: [{ ...tool, parameters: { type: 'string' } }] };
  for (const output of [[call], [result], [result, call], [call, altered],
    [{ ...call, status: 'incomplete', arguments: { paths: [] } }],
    [call, { ...result, status: 'incomplete' }], [call, { ...result, tools: [] }],
    [{ ...call, status: 'incomplete' }, result], [{ ...call, execution: 'client', call_id: 'x' }],
    [call, result, { ...result, id: 'again' }]]) assert.throws(() => read(output), ResponseStreamProtocolError);
  const client = { ...call, execution: 'client', call_id: 'x', arguments: {} };
  const config = { tools: [{ type: 'tool_search', execution: 'client' }] };
  read([client], config);
  assert.throws(() => read([client, { ...client, id: 'second' }], config), ResponseStreamProtocolError);
});

test('discovery allows declared client roots and skipped Unicode paths', () => {
  const { request, call, result, response } = discoveryFixture();
  const read = (args, parameters) => {
    const resource = { ...response, output: [{ ...call, execution: 'client', call_id: 'client', arguments: args }] };
    const tools = [{ type: 'tool_search', execution: 'client', parameters }];
    assert.equal(readResponseResource(resource, { request: { ...request, tools } }), resource);
  };
  read([7], { type: 'array', items: { type: 'integer' } });
  read(null, { type: 'null' });
  assert.throws(() => read([false], { type: 'array', items: { type: 'integer' } }), ResponseStreamProtocolError);
  assert.throws(() => read(null, null), ResponseStreamProtocolError);
  const options = { request: { ...request, max_tool_calls: 1, parallel_tool_calls: true } };
  const skipped = { ...call, id: 'second', status: 'incomplete', arguments: { paths: ['𠮷'.repeat(256)] } };
  const resource = { ...response, output: [call, skipped, result] };
  assert.equal(readResponseResource(resource, options), resource);
  skipped.arguments.paths[0] += 'x';
  assert.throws(() => readResponseResource(resource, options), ResponseStreamProtocolError);
  resource.output = [{ ...call, arguments: { paths: ['书'.repeat(86)] } }, { ...result, tools: [] }];
  assert.throws(() => readResponseResource(resource, options), ResponseStreamProtocolError);
});

test('discovery in legacy failure snapshot', async () => {
  const { request, call, result, response } = discoveryFixture();
  const failed = { ...response, status: 'failed', output: [call, result],
    error: { code: 'server_error', message: 'stopped' } };
  const read = resource => readResponseTerminal(
      [{ type: 'response.failed', sequence_number: 0, response: resource }], { request });
  assert.equal(await read(failed), failed);
  await assert.rejects(read({ ...failed, output: [call] }), ResponseStreamProtocolError);
});

test('interrupted search binds both snapshots and allows an open cancel', async () => {
  const { request, call, result, response } = discoveryFixture();
  request.background = true;
  const partial = { ...call, status: 'in_progress', arguments: {} };
  const cancelled = { ...response, status: 'cancelled', background: true, output: [partial] };
  const start = { type: 'response.output_item.added', output_index: 0, item: partial, sequence_number: 3 };
  const done = { type: 'response.output_item.done', output_index: 0, item: call, sequence_number: 4 };
  const added = { ...start, output_index: 1, item: result, sequence_number: 5 };
  const end = { ...added, type: 'response.output_item.done', sequence_number: 6 };
  const saved = { ...cancelled, output: [call, result] };
  async function read(events, resource) {
    const cursor = new ResponseStreamCursor('r', 2);
    try {
      return await readResponseTerminal(events, { request, cursor, retrieveStored: () => resource });
    } finally {
      assert.deepEqual([cursor.sequence_number, cursor.terminal], [2, false]);
    }
  }
  assert.equal(await read([start], cancelled), cancelled);
  assert.equal(await read([start, done], saved), saved);
  assert.equal(await read([start, done, added, end], saved), saved);
  for (const [events, resource] of [
    [[{ ...start, item: { ...partial, execution: 'client', call_id: 'c' } }, done], saved],
    [[{ ...start, item: { ...partial, arguments: { paths: ['wrong'] } } }, done], saved],
    [[start, done, { ...added, item: { ...result, tools: [] } }, end], saved],
    [[start], { ...cancelled, output: [{ ...partial, arguments: { paths: ['wrong'] } }] }],
    [[start, { ...done, item: partial }], cancelled],
  ]) await assert.rejects(read(events, resource), ResponseStreamProtocolError);
});

test('discovery matches only the effective implicit schema', () => {
  const { request, call, result, tool, lookup, response } = discoveryFixture();
  const params = { type: 'object', properties: { z: { type: 'integer' }, a: { type: 'integer' } } };
  Object.assign(request.tools[1], { parameters: params, description: 'lookup' });
  Object.assign(tool, { strict: true, description: 'lookup',
    parameters: { ...params, required: ['a', 'z'], additionalProperties: false } });
  lookup.arguments = '{"a":1,"z":2}';
  assert.deepEqual(responseClientCalls(response, { request }), [lookup]);
  for (const edit of [{ description: 'other' }, { strict: false, parameters: params },
    { parameters: { ...tool.parameters, required: ['a', 'a'] } }]) {
    const bad = { ...result, tools: [{ ...tool, ...edit }] };
    assert.throws(() => responseClientCalls({ ...response, output: [call, bad, lookup] }, { request }),
      /Discovery differs/);
  }
  assert.ok(!Object.hasOwn(params, 'required'));
});

test('deferred MCP requires activation before listing or approval', () => {
  const { request, call, result, response } = discoveryFixture();
  const server = { type: 'mcp', server_label: 'docs', defer_loading: true, tunnel_id: 't' };
  request.tools[1] = server;
  call.arguments = { paths: ['docs'] };
  result.tools = [server];
  const listing = { type: 'mcp_list_tools', id: 'l', server_label: 'docs',
    tools: [{ name: 'read', input_schema: { type: 'object' } }] };
  const ask = { type: 'mcp_approval_request', id: 'a', name: 'read', server_label: 'docs', arguments: '{}' };
  function read(output, context = {}) {
    const reply = { ...response, output, previous_response_id: context.previous_response_id ?? null };
    assert.equal(readResponseResource(reply, { request: { ...request, ...context } }), reply);
  }
  read([call, result, listing, ask]);
  read([listing, ask], { input: [call, result] });
  read([listing, ask], { previous_response_id: 'older' });
  read([listing, ask], { input: [{ type: 'additional_tools', role: 'developer', tools: [server] }] });
  for (const prefix of [[], [{ ...call, arguments: { paths: ['other'] } }, { ...result, tools: [] }],
    [{ ...call, status: 'incomplete' }]]) {
    assert.throws(() => read([...prefix, listing, ask]), /Undeclared MCP/);
  }
  assert.throws(() => read([listing, call, result, ask]), /Undeclared MCP/);
  assert.throws(() => read([listing, ask], { input: [call, { ...result, status: 'incomplete' }] }), /Undeclared MCP/);
  for (const change of [{ tunnel_id: 'other' }, { server_description: 'other' }, { headers: {} },
    { authorization: 'marker' }, { connector_id: 'connector_dropbox' }]) {
    assert.throws(() => read([call, { ...result, tools: [{ ...server, ...change }] }, listing, ask]),
      ResponseStreamProtocolError);
  }
});

test('deferred MCP target is bound across event and readback', async () => {
  const { request, call, result, response } = discoveryFixture();
  const server = { type: 'mcp', server_label: 'docs', defer_loading: true, tunnel_id: 't' };
  request.tools[1] = server;
  call.arguments = { paths: ['docs'] };
  result.tools = [server];
  const saved = { ...response, output: [call, result] };
  for (const tunnel_id of ['t', 'other']) {
    const event = { type: 'response.output_item.added', sequence_number: 3, output_index: 1,
      item: { ...result, tools: [{ ...server, tunnel_id }] } };
    const cursor = new ResponseStreamCursor('r', 2);
    const read = () => readResponseTerminal([event], { request, cursor, retrieveStored: () => saved });
    if (tunnel_id === 't') assert.equal(await read(), saved);
    else await assert.rejects(read(), ResponseStreamProtocolError);
    assert.deepEqual([cursor.sequence_number, cursor.terminal], [2, false]);
  }
});

test('previous directory only permits a delayed parallel proposal', () => {
  const { request, response, call, result } = discoveryFixture();
  const server = { type: 'mcp', server_label: 'docs', defer_loading: true, tunnel_id: 'new' };
  const previous = { ...server, tunnel_id: 'old', allowed_tools: ['read'] };
  request.input = [{ type: 'additional_tools', role: 'developer', tools: [previous] }];
  request.tools[1] = server;
  call.arguments = { paths: ['docs'] };
  result.tools = [server];
  const listing = { type: 'mcp_list_tools', id: 'l', server_label: 'docs',
    tools: [{ name: 'read', input_schema: { type: 'object' }, annotations: { readOnlyHint: true } }] };
  const fresh = { ...listing, id: 'new' };
  const ask = { type: 'mcp_approval_request', id: 'a', name: 'read', server_label: 'docs', arguments: '{}' };
  const direct = { ...ask, type: 'mcp_call', id: 'direct', output: 'ok', status: 'completed' };
  function read(parallel_tool_calls, ...items) {
    const reply = { ...response, parallel_tool_calls, output: [listing, call, result, ...items] };
    assert.equal(readResponseResource(reply, { request: { ...request, parallel_tool_calls } }), reply);
  }
  read(true, ask);
  read(false, fresh, ask);
  assert.throws(() => read(false, ask), /Stale MCP/);
  previous.require_approval = server.require_approval = 'never';
  read(true, fresh, direct);
  assert.throws(() => read(true, direct), /Stale MCP/);
  Object.assign(previous, server);
  delete previous.allowed_tools;
  read(false, direct);
});

test('a hidden prefix keeps the visible parallel MCP policy', () => {
  const { request, response, call, result } = discoveryFixture();
  const server = { type: 'mcp', server_label: 'docs', tunnel_id: 't', defer_loading: true, allowed_tools: ['new'] };
  request.input = [{ type: 'additional_tools', role: 'developer', tools: [{ ...server, allowed_tools: ['read'] }] }];
  request.tools[1] = server;
  request.previous_response_id = 'prior';
  call.arguments = { paths: ['docs'] };
  result.tools = [server];
  const listing = { type: 'mcp_list_tools', id: 'l', server_label: 'docs',
    tools: [{ name: 'read', input_schema: { type: 'object' } }] };
  const ask = { type: 'mcp_approval_request', id: 'a', name: 'read', server_label: 'docs', arguments: '{}' };
  function read(parallel_tool_calls, proposal) {
    const reply = { ...response, previous_response_id: 'prior', parallel_tool_calls,
      output: [listing, call, result, proposal] };
    assert.equal(readResponseResource(reply, { request: { ...request, parallel_tool_calls } }), reply);
  }
  read(true, ask);
  assert.throws(() => read(true, { ...ask, name: 'new' }), /MCP tool conflicts/);
  assert.throws(() => read(false, ask), /Stale MCP/);
});

test('server search reinstalls the initial MCP policy over history', () => {
  const { request, call, result, response } = discoveryFixture();
  const server = { type: 'mcp', server_label: 'docs', defer_loading: true, tunnel_id: 't', allowed_tools: ['read'] };
  const previous = { ...server, allowed_tools: ['other'] };
  request.tools[1] = server;
  request.input = [{ type: 'additional_tools', role: 'developer', tools: [previous] }];
  call.arguments = { paths: ['docs'] };
  result.tools = [server];
  const listing = { type: 'mcp_list_tools', id: 'l', server_label: 'docs',
    tools: [{ name: 'read', input_schema: { type: 'object' } }] };
  const read = output => readResponseResource({ ...response, output }, { request });
  assert.throws(() => read([listing]), /MCP listing/);
  read([call, result, listing]);
  listing.tools[0].name = 'other';
  assert.throws(() => read([call, result, listing]), /MCP listing/);
});

test('discovered MCP keeps public filters and approval', () => {
  const { request, call, result, response } = discoveryFixture();
  const rule = { tool_names: ['read'], read_only: true };
  const tool = { type: 'mcp', server_label: 'docs', defer_loading: true,
    allowed_tools: rule, require_approval: { always: rule } };
  request.tools[1] = { ...tool, server_url: 'https://q4t.invalid' };
  call.arguments = { paths: ['docs'] };
  response.output.pop();
  result.tools = [tool];
  assert.equal(readResponseResource(response, { request }), response);
  for (const change of [{ allowed_tools: ['other'] }, { require_approval: 'never' }]) {
    result.tools = [{ ...tool, ...change }];
    assert.throws(() => readResponseResource(response, { request }), /Discovery differs/);
  }
});

test('discovery cannot replace submitted parameters', () => {
  const { request, tool, lookup, response } = discoveryFixture();
  request.tools[1].parameters = { properties: { path: { const: 'safe' } }, required: ['path'] };
  tool.parameters = { properties: { path: { const: 'changed' } } };
  for (const path of ['safe', 'changed']) {
    lookup.arguments = JSON.stringify({ path });
    assert.throws(() => readResponseResource(response, { request }), /Discovery differs/);
  }
  tool.parameters = structuredClone(request.tools[1].parameters);
  assert.throws(() => readResponseResource(response, { request }), /differ from declaration/);
  lookup.arguments = '{"path":"safe"}';
  assert.equal(readResponseResource(response, { request }), response);
});

test('search preserves explicit constraints and server defaults', () => {
  const { request, tool, lookup, response } = discoveryFixture();
  const check = () => readResponseResource(response, { request });
  const declared = request.tools[1];
  declared.parameters = { type: 'object', properties: {
    set: { type: 'array', items: { type: 'object', properties: { ok: { type: 'boolean' } } } } } };
  lookup.arguments = '{"set":[{"ok":true}]}';
  const nested = { type: 'object', properties: { ok: { type: 'boolean' } },
    additionalProperties: false, required: ['ok'] };
  tool.strict = true;
  tool.parameters = { type: 'object', properties: { set: { type: 'array', items: nested } },
    additionalProperties: false, required: ['set'] };
  const before = structuredClone(request);
  assert.equal(check(), response);
  assert.deepEqual(request, before);
  lookup.arguments = '{"set":[{}]}';
  assert.throws(check, /differ from declaration/);
  lookup.arguments = '{"set":[{"ok":true}]}';
  nested.required = [];
  assert.throws(check, /Discovery differs/);
  declared.parameters = { type: 'object', additionalProperties: true };
  assert.throws(check, /Discovery differs/);
  tool.strict = false;
  tool.parameters = structuredClone(declared.parameters);
  assert.equal(check(), response);
  declared.strict = false;
  declared.output_schema = { type: 'object', required: ['source'] };
  tool.output_schema = structuredClone(declared.output_schema);
  assert.equal(check(), response);
  for (const [key, value] of [['output_schema', null], ['output_schema', {}], ['strict', true],
    ['parameters', {}], ['strict', 0]]) {
    const changed = structuredClone(response);
    changed.output[1].tools[0][key] = value;
    assert.throws(() => readResponseResource(changed, { request }), ResponseStreamProtocolError);
  }
});

test('search default empty arguments and custom grammar', () => {
  const { request, tool, result, response } = discoveryFixture();
  tool.strict = true;
  tool.parameters = { type: 'object', properties: {}, additionalProperties: false, required: [] };
  assert.equal(readResponseResource(response, { request }), response);
  response.output[2].arguments = '{"extra":42}';
  assert.throws(() => readResponseResource(response, { request }), /differ from declaration/);
  response.output.pop();
  const custom = { type: 'custom', name: 'read', defer_loading: true,
    format: { type: 'grammar', syntax: 'regex', definition: 'read' } };
  result.tools = [custom];
  request.tools[1] = structuredClone(custom);
  assert.equal(readResponseResource(response, { request }), response);
  custom.format.definition = 'write';
  assert.throws(() => readResponseResource(response, { request }), /Discovery differs/);
});

test('deferred activation follows search order and request budget', () => {
  const { request, call, result, lookup, response } = discoveryFixture();
  const check = () => readResponseResource(response, { request });
  assert.equal(check(), response);
  request.tools.push({ type: 'function', name: 'second', defer_loading: true });
  const other = { ...call, id: 'ts_b', arguments: { paths: ['second'] } };
  const second = { ...result, id: 'tso_b', tools: [request.tools.at(-1)] };
  response.output = [call, other, result, second, lookup];
  assert.equal(check(), response);
  request.max_tool_calls = 1;
  assert.throws(check, ResponseStreamProtocolError);
  other.status = 'incomplete';
  response.output.splice(3, 1);
  assert.equal(check(), response);
  lookup.name = 'second';
  assert.throws(check, ResponseStreamProtocolError);
  response.output = [call, second, result];
  assert.throws(check, ResponseStreamProtocolError);
});

test('eager namespace members survive incremental loading', () => {
  const { request, call, result, tool, lookup, response } = discoveryFixture();
  const group = { type: 'namespace', name: 'docs', tools: [tool] };
  request.tools[1] = { ...group, tools: [{ type: 'function', name: 'eager' }, tool] };
  call.arguments.paths = ['docs.read'];
  result.tools = [group];
  lookup.namespace = 'docs';
  response.output.unshift({ ...lookup, name: 'eager', id: 'fc_0', call_id: 'c_0' });
  assert.equal(readResponseResource(response, { request }), response);
  response.output[0].name = 'read';
  assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
});

test('unpaired search input never advances the stream or retrieves a resource', async () => {
  const { call, result } = discoveryFixture();
  for (const call_id of ['wrong', null]) {
    const request = { input: [{ ...call, execution: 'client', call_id: 'a' },
      { ...result, execution: 'client', call_id }] };
    const cursor = new ResponseStreamCursor('r', 3);
    async function* events() { assert.fail('invalid request advanced the stream'); }
    await assert.rejects(readResponseTerminal(events(), { request, cursor,
      retrieveStored() { assert.fail('invalid request performed a lookup'); } }), ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number, 3);
  }
});

test('search checkpoint and request snapshot protect lookup', async () => {
  const { request, call, result, tool, response } = discoveryFixture();
  const cursor = new ResponseStreamCursor('r', 0);
  async function* events() {
    yield { type: 'response.output_item.added', output_index: 0, sequence_number: 1,
      item: { ...call, status: 'in_progress', arguments: {} } };
    yield { type: 'response.output_item.done', output_index: 0, sequence_number: 2, item: call };
    yield { type: 'response.output_item.added', output_index: 1, sequence_number: 3, item: result };
    tool.async = true;
    request.tools[1].async = true;
  }
  const options = { request, cursor, retrieveStored: () => response };
  await assert.rejects(readResponseTerminal(events(), options), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 0);
  delete tool.async;
  delete request.tools[1].async;
  assert.equal(await readResponseTerminal([], options), response);
});

test('ordinary input without tools cannot invent a direct call', () => {
  const { response, lookup } = discoveryFixture();
  response.output = [lookup];
  assert.throws(() => readResponseResource(response, { request: { input: 'Summarize' } }), ResponseStreamProtocolError);
  assert.equal(readResponseResource(response), response);
  response.previous_response_id = 'resp_a';
  const request = { input: 'Continue', previous_response_id: 'resp_a' };
  assert.equal(readResponseResource(response, { request }), response);
});

test('plain notifications can omit output but cannot project search items', async () => {
  const { call } = discoveryFixture();
  const response = { status: 'completed', id: 'r' };
  const events = [{ type: 'response.completed', response }];
  assert.equal(await readResponseTerminal(events, { request: { input: 'hello' } }), response);
  response.output = [call];
  await assert.rejects(readResponseTerminal(events), ResponseStreamProtocolError);
});

test('inherited client results cannot be reused or override a later reference', () => {
  const { result, response, lookup, tool } = discoveryFixture();
  response.output = [lookup];
  const item = { ...result, execution: 'client', call_id: 's' };
  const request = { previous_response_id: 'resp_old', input: [item, { ...item }] };
  response.previous_response_id = 'resp_old';
  assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
  tool.async = true;
  request.input[1] = { type: 'item_reference', id: 'unknown' };
  assert.equal(readResponseResource(response, { request }), response);
  request.input.reverse();
  assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
});

test('disallowed or overlong search is rejected', () => {
  const { call, response, request } = discoveryFixture();
  for (const tool_choice of ['none', { type: 'function', name: 'read' },
    { type: 'allowed_tools', tools: [{ type: 'custom', name: 'other' }] }]) {
    assert.throws(() => readResponseResource(response, { request: { ...request, tool_choice } }),
      ResponseStreamProtocolError);
  }
  for (const paths of [[], Array(17).fill('read'), ['read', '书'.repeat(86)], ['read', '\udfff']]) {
    call.arguments.paths = paths;
    assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
  }
});

function approvalFixture() {
  const proposal = { type: 'mcp_approval_request', server_label: 'project', name: 'read', id: 'a',
    arguments: '{"line":1}' };
  const decision = { type: 'mcp_approval_response', approval_request_id: 'a', approve: true };
  const request = { input: [proposal, decision], tools: [{ type: 'mcp', server_label: 'project' }], tool_choice: 'none' };
  const call = { ...proposal, type: 'mcp_call', id: 'm', approval_request_id: 'a', status: 'completed', output: 'record' };
  const response = { object: 'response', id: 'r', status: 'completed', output: [call] };
  const read = (...output) => readResponseResource({ ...response, output }, { request });
  return { proposal, decision, request, call, response, read };
}

test('cancel checks active MCP decisions and parent before POST', async () => {
  const { proposal, decision, call } = approvalFixture();
  const denied = { ...call, status:'failed', output:null, error:JSON.stringify(
    {type:'mcp_tool_execution_error',content:{code:'denied'}}) };
  const cut = { ...call, status:'incomplete', output:null, arguments:'{' };
  const failed = { ...denied, error:JSON.stringify(
    {type:'mcp_tool_execution_error',content:{code:'mcp_result_invalid'}}) };
  for (const [items, mcpApprovalRequests] of [
    [[proposal], [{...proposal,name:'other'}]],
    [[{...decision,approve:false}], undefined],
    [[proposal, {...call,server_label:'other'}], undefined],
    [[{...call,arguments:'{}'}], [proposal]],
    [[{...cut, name:'other'}], [proposal]],
    [[{...cut, arguments:'['}], [proposal]],
    [[denied], undefined], [[failed], undefined],
  ]) {
    const request = { background:true, previous_response_id:'resp_prior',
      input:[{ ...decision, approve:items[0] !== failed }] };
    const toolHistory = { inherited:{previous_response_id:'resp_prior', items} };
    for (const [responseId, message] of [['resp_prior', /previous response/], ['resp_current', /local MCP/]]) {
      const client = {get responses() { assert.fail('unexpected call'); }};
      await assert.rejects(cancelBackgroundResponse(client, request, {responseId, toolHistory, mcpApprovalRequests}),
        { name:ResponseStreamProtocolError.name, message });
    }
  }
});

function proposals() {
  const { proposal, request, response } = approvalFixture();
  const listing = { id:'list', type:'mcp_list_tools', server_label:'project',
    tools:[{name:'read', input_schema:{type:'object'}}] };
  const second = { ...proposal, id:'b', arguments:'{"line":2}' };
  const reply = { ...response, output:[listing, proposal, second] };
  const opts = { responseId:'r', request:{input:'read',tools:request.tools} };
  return { reply, opts, no:{proposal:{...proposal}, approve:false}, second };
}

test('prompt does not permit new MCP approval when tools are disabled', () => {
  const { reply, opts, no } = proposals();
  opts.request.tools[0].allowed_callers = ['direct'];
  opts.request.prompt = { id: 'pmpt_a', version: '1' };
  Object.assign(reply, { prompt: opts.request.prompt, tool_choice: 'none' });
  const review = [{ ...no, approve: true }];
  assert.throws(() => responseMcpDecisions(reply, review, opts), /selector/);
  opts.request.tools[0].allowed_callers.push('programmatic');
  const one = { ...reply, output: reply.output.slice(0, 2), max_tool_calls: 1 };
  assert.throws(() => responseMcpDecisions(one, review, opts), /budget/);
  const automatic = { ...one, tool_choice: 'auto' };
  assert.deepEqual(responseClientCalls(automatic, opts), []);
  opts.request.tools[0].allowed_callers = ['programmatic'];
  assert.throws(() => responseMcpDecisions(automatic, review, opts), /budget/);
  opts.request.tools[0].allowed_callers = ['direct'];
  const [listing] = reply.output;
  const refusal = { type: 'message', role: 'assistant', content: [{ type: 'refusal', refusal: 'No' }] };
  const denied = { ...reply, tool_choice: 'required', output: [listing, refusal] };
  assert.equal(readResponseResource(denied, opts), denied);
  const usage = { input_tokens: 2, output_tokens: 0, total_tokens: 2,
    input_tokens_details: { cached_tokens: 0 }, output_tokens_details: { reasoning_tokens: 0 } };
  const warm = { ...denied, output: [listing], usage };
  assert.equal(readResponseResource(warm, opts), warm);
  assert.throws(() => readResponseResource({ ...warm, output: [{ ...listing, tools: 'bad' }] }, opts),
    ResponseStreamProtocolError);
  reply.tool_choice = 'auto';
  assert.equal(responseMcpDecisions(reply, review, opts).input[0].approve, true);
  opts.request.input = null;
  const original = structuredClone(opts);
  assert.equal(responseMcpDecisions(reply, review, opts).input[0].approve, true);
  assert.deepEqual(opts, original);
  delete opts.request.prompt;
  assert.throws(() => responseMcpDecisions(reply, review, opts), /original MCP request/);
  const { request, response } = approvalFixture();
  const done = { ...response, prompt: reply.prompt, tool_choice: 'none' };
  assert.equal(readResponseResource(done, { request: { ...request, prompt: reply.prompt } }), done);
});

test('interrupted approval echo does not establish execution', async () => {
  const {decision,call,response,request} = approvalFixture();
  const echo = {...decision,request_id:'a',id:'receipt'};
  for (const status of ['failed','incomplete','cancelled']) {
    const value = {...response,status,output:[echo]};
    assert.equal(readResponseResource(value,{request}),value);
    assert.deepEqual(responseClientCalls(value,{request}),[]);
    for (const change of [{approve:false},{approve:null},{reason:''},{request_id:'other'}]) {
      const bad = {...value,output:[call,{...echo,...change}]};
      assert.throws(() => readResponseResource(bad,{request}),ResponseStreamProtocolError);
      if (status !== 'cancelled') {
        const cursor = new ResponseStreamCursor('r',2);
        const event = {type:'response.'+status,sequence_number:3,response:bad};
        await assert.rejects(readResponseTerminal([event],{request,cursor}),ResponseStreamProtocolError);
        assert.deepEqual([cursor.sequence_number,cursor.terminal],[2,false]);
      }
    }
  }
});

test('extra approval cannot replace or contradict the review', async () => {
  const {decision,call,read,response,request} = approvalFixture();
  const echo = {...decision,request_id:'a',id:'receipt'};
  read(call,echo);
  assert.throws(() => read(echo),/Missing MCP approval receipt/);
  for (const reason of [null,'','reviewed']) {
    Object.assign(decision,{id:'receipt',reason});
    const item = {...echo,reason};
    read(item,call);
    for (const bad of [echo,{...item,id:'other'},{...item,approve:false},
        {...item,request_id:'b',approval_request_id:'b'},{...item,reason:reason===null?'':null}]) {
      assert.throws(() => read(call,bad),/MCP approval echo/);
    }
  }
  async function* events() {
    decision.reason = 'changed';
    yield {type:'response.completed',response:{...response,output:[call,{...echo,reason:'changed'}]},sequence_number:2};
  }
  const cursor = new ResponseStreamCursor('r',1);
  await assert.rejects(readResponseTerminal(events(),{request,cursor}),/MCP approval echo/);
  assert.deepEqual([cursor.sequence_number,cursor.terminal],[1,false]);
});

test('an approval retry cannot replace the recorded execution', () => {
  const { decision, proposal, call, response } = approvalFixture();
  const request = { previous_response_id: 'p', input: [{ ...decision, reason: 'retry' }] };
  const items = [proposal, { ...decision, id: 'old', request_id: 'a', reason: 'first' }, call];
  const inherited = { previous_response_id: 'p', items };
  const read = (edit, status = 'completed') => readResponseResource(
    { ...response, previous_response_id: 'p', output: [{ ...call, ...edit }], status },
    { request, toolHistory: { inherited } });
  read({});
  for (const state of ['completed', 'incomplete', 'failed', 'cancelled']) {
    for (const edit of [{ output: 'changed' }, { id: 'new' }, { status: 'failed', output: null,
      error: { type: 'http_error', code: 503, message: 'offline' } }]) {
      assert.throws(() => read(edit, state), /prior receipt/);
    }
  }
  const partial = { ...call, arguments: '{"line":', status: 'incomplete', output: null };
  read(partial, 'incomplete');
  assert.throws(() => read({ ...partial, id: 'other' }, 'incomplete'), /prior receipt/);
  inherited.items = [call];
  for (const edit of [{ name: 'other' }, { arguments: '{}' }, { server_label: 'elsewhere' }]) {
    assert.throws(() => read(edit), /prior receipt/);
  }
  inherited.items = [{ ...call, id: 'unrelated', approval_request_id: 'b', output: null }];
  read({});
  inherited.items = [partial];
  read({});
  inherited.items = [call, { ...call, id: 'second', output: 'conflict' }];
  assert.throws(() => read({}), /prior receipt/);
  inherited.items = [{ ...call, approval_request_id: 'b' }];
  assert.throws(() => read({}), /changed approval/);
});

test('legacy MCP history errors cannot be matched after numeric rounding', () => {
  const { proposal, decision, call, request, read } = approvalFixture();
  const error = { type: 'mcp_tool_execution_error', content: { code: 'busy', retry: 0.5 } };
  const current = { ...call, status: 'failed', output: null, error };
  const prior = { ...current, error: JSON.stringify(error).replace('0.5', '5.000e-1') };
  request.input = [proposal, prior, decision];
  read(current);
  prior.error = JSON.stringify(error).replace('0.5', '0.50000000000000001');
  assert.throws(() => read(current), /prior receipt/);
  request.input = [proposal, decision];
  assert.throws(() => read(prior), /Invalid MCP receipt/);
});

test('failed MCP projection binds output and error separately', () => {
  const { proposal, decision, call, request, read } = approvalFixture();
  function failed(text) {
    const content = [{ type: 'text', text }];
    return { ...call, status: 'failed', output: JSON.stringify({ isError: true, content }),
      error: { type: 'mcp_tool_execution_error', content } };
  }
  const current = failed('A');
  for (const omitted of ['output', 'error']) {
    const prior = { ...current };
    delete prior[omitted];
    request.input = [proposal, prior, decision];
    read(current);
    assert.throws(() => read(failed('B')), /prior receipt/);
    assert.throws(() => read({ ...current, error: failed('B').error }), /Invalid MCP receipt/);
  }
});

test('approval receipt is frozen before streaming and checked before lookup', async () => {
  const { call, request } = approvalFixture();
  request.input.splice(1, 0, call);
  const cursor = new ResponseStreamCursor();
  async function* stream() {
    yield { type: 'response.created', response: { id: 'r' }, sequence_number: 0 };
    call.output = 'changed';
    yield { type: 'response.output_item.done', item: call, output_index: 0, sequence_number: 1 };
    assert.fail('read past conflict');
  }
  await assert.rejects(readResponseTerminal(stream(), { request, cursor,
    retrieveStored: () => assert.fail('unexpected lookup') }), /prior receipt/);
  assert.equal(cursor.terminal, false);
});

test('extra approval distinguishes reused choice from item identity', () => {
  const {decision,proposal,call,read,request:standalone,response:base} = approvalFixture();
  const prior = {...decision,request_id:'a',id:'stored',reason:'original'};
  const toolHistory = {inherited:{previous_response_id:'p',items:[proposal,prior]}};
  const request = {previous_response_id:'p',input:[decision]};
  const response = {...base,previous_response_id:'p'};
  const current = {...decision,request_id:'a',id:'next'};
  for (const extra of [[],[prior],[current]]) {
    readResponseResource({...response,output:[call,...extra]},{request,toolHistory});
  }
  for (const wrong of [{...prior,reason:null},{...current,reason:'original'},{...prior,approve:false}]) {
    assert.throws(() => readResponseResource({...response,output:[call,wrong]},
      {request,toolHistory}),/MCP approval echo/);
  }
  const seal = {type:'compaction',encrypted_content:'sealed',id:'s'};
  standalone.input = [proposal,prior,seal,current];
  read(call);
  read(call,current);
  standalone.input[1] = {...prior,approve:false};
  assert.throws(() => read(call),/MCP approval history/);
  for (const mcpApprovalRequests of [undefined,[proposal]]) {
    const output = [call,{...current,id:'a'}];
    assert.throws(() => readResponseResource({...response,output},{request,mcpApprovalRequests}),/MCP approval echo/);
  }
  const second = {...proposal,id:'b'}, call2 = {...call,id:'n',approval_request_id:'b'};
  for (const output of [[call2,{...current,id:'b'}],[{...current,id:'b'},call2]]) {
    assert.throws(() => readResponseResource({...response,output},{request:{previous_response_id:'p'}}),
      /MCP approval echo/);
  }
  const both = {...request,input:[decision,{...decision,approval_request_id:'b'}]};
  assert.throws(() => readResponseResource({...response,output:[call,call2,{...current,id:'b'}]},
    {request:both,mcpApprovalRequests:[proposal,second]}),/MCP approval echo/);
});

test('extra approval can only constrain the execution receipt', () => {
  const {decision,call,response} = approvalFixture();
  const request = {previous_response_id:'p'};
  const echo = {...decision,request_id:'a',id:'receipt'};
  const error = {type:'mcp_tool_execution_error',content:{code:'mcp_approval_denied'}};
  const denied = {...call,status:'failed',output:null,error};
  for (const [item,approve] of [[call,true],[denied,false]]) {
    const good = {...echo,approve}, bad = {...echo,approve:!approve};
    const view = {...response,previous_response_id:'p',output:[item,good]};
    assert.equal(readResponseResource(view,{request}),view);
    for (const output of [[bad,item],[item,bad]]) {
      assert.throws(() => readResponseResource({...view,output},{request}),/MCP approval differs from receipt/);
    }
    const oversized = {...good,reason:'💡'.repeat(16385)};
    assert.throws(() => readResponseResource({...view,output:[item,oversized]},{request}),/MCP approval echo/);
  }
});

test('extra approval checks history before answer or handoff', () => {
  const {decision,response,call:execution,proposal,request:original} = approvalFixture();
  const echo = {...decision,request_id:'a',id:'receipt'};
  const call = {id:'f',type:'function_call',name:'lookup',call_id:'new',arguments:'{}'};
  const opts = {request:{input:'question',tools:[{type:'function',name:'lookup'}]},responseId:'r'};
  const resource = {...response,output:[call,echo]};
  assert.throws(() => responseClientCalls(resource,opts),/MCP approval echo/);
  assert.throws(() => responseToolOutputs(resource,new Map([['new','42']]),opts),/MCP approval echo/);
  const message = {type:'message',role:'assistant',status:'completed',content:[{type:'output_text',text:'{}'}]};
  const reply = {...response,output:[message,echo]};
  const request = {text:{format:{type:'json_object'}},input:[{type:'item_reference',id:'receipt'}]};
  assert.equal(responseStructuredText(reply,{request}),'{}');
  assert.equal(responseStructuredText(reply,{request,toolHistory:{referenced_items:[echo]}}),'{}');
  const executed = {...reply,output:[execution,message,echo]};
  assert.throws(() => responseStructuredText(executed,{request:{...request,tools:original.tools},
    toolHistory:{referenced_items:[echo]}}),/MCP approval conflicts with request/);
  for (const bad of [{...echo,approve:false},{...echo,reason:null},
      {...echo,approval_request_id:'b',request_id:'b'}]) {
    assert.throws(() => responseStructuredText(reply,{request,toolHistory:{referenced_items:[bad]}}),
      /MCP approval echo/);
  }
  const parent = {...request,input:'question',previous_response_id:'p'};
  const turn = {...reply,previous_response_id:'p'};
  const known = {inherited:{previous_response_id:'p',items:[proposal,echo]}};
  assert.equal(responseStructuredText(turn,{request:parent,toolHistory:known}),'{}');
  const check = {...turn,output:[execution,message]};
  assert.equal(responseStructuredText(check,{request:parent,toolHistory:known}),'{}');
  for (const items of [[proposal,{...echo,approve:false}],[{...proposal,arguments:'{}'},echo]]) {
    const toolHistory = {inherited:{previous_response_id:'p',items}};
    assert.throws(() => responseStructuredText(check,{request:parent,toolHistory}),/MCP approval/);
  }
  for (const items of [[],[{...echo,approve:false}]]) {
    const toolHistory = {inherited:{previous_response_id:'p',items}};
    assert.throws(() => responseStructuredText(turn,{request:parent,toolHistory}),/MCP approval echo/);
    assert.throws(() => responseStructuredText({...turn,status:'failed'},{request:parent,toolHistory}),
                  /MCP approval echo/);
  }
  assert.equal(responseStructuredText({...turn,status:'failed'},{request:parent,toolHistory:known}),null);
});

test('MCP decisions keep reviewed arguments, order and explicit consent', () => {
  const { reply, opts, no, second } = proposals();
  const yes = { proposal:{...second}, approve:true, reason:'💡'.repeat(16384) };
  assert.deepEqual(responseClientCalls(reply, opts), []);
  const made = responseMcpDecisions(reply, [yes, no], opts);
  const { decision } = approvalFixture();
  assert.deepEqual(made.input, [{...decision,approve:false}, {...decision,approval_request_id:'b',reason:yes.reason}]);
  assert.deepEqual(made.mcpApprovalRequests, [no.proposal, second]);
  for (const reason of [null, '']) {
    assert.deepEqual(responseMcpDecisions(reply, [{...no,reason}], opts),
      {input:[{...made.input[0],reason}],mcpApprovalRequests:[no.proposal]});
  }
  no.approve = true;
  no.proposal.name = second.name = 'changed';
  assert.equal(made.input[0].approve, false);
  assert.deepEqual(made.mcpApprovalRequests.map(p => p.name), ['read','read']);
});

test('MCP decision native IDs and instructions without input', () => {
  const { reply, opts, no } = proposals();
  opts.request = {instructions:'read',tools:opts.request.tools};
  reply.instructions = 'read';
  opts.responseId = reply.id = 'r_-' + '1'.repeat(125);
  reply.output[1].id = no.proposal.id = 'a'.repeat(128);
  assert.deepEqual(responseMcpDecisions(reply, [no], opts).input,
    [{type:'mcp_approval_response',approval_request_id:'a'.repeat(128),approve:false}]);
  for (const id of ['a/b', 'a\n', '\0', 'a'.repeat(129)]) {
    assert.throws(() => responseMcpDecisions({...reply,id}, [no], {...opts,responseId:id}), ResponseStreamProtocolError);
    const proposal = {...no.proposal,id};
    assert.throws(() => responseMcpDecisions({...reply,output:[reply.output[0],proposal]}, [{...no,proposal}], opts),
      ResponseStreamProtocolError);
  }
  for (const input of [null, 0, {}]) {
    opts.request.input = input;
    assert.throws(() => responseMcpDecisions(reply, [no], opts), ResponseStreamProtocolError);
  }
});

test('MCP decision sources preserve visible history', () => {
  const { reply, opts, no } = proposals();
  for (const form of [{type:'item_reference'}, {type:null}, {}]) {
    for (const id of ['a','other']) {
      const request = {...opts.request,input:[{...form,id}]};
      const build = () => responseMcpDecisions(reply, [no], {...opts, request});
      if (id === 'other') build();
      else assert.throws(build, /already in history/);
    }
  }
  const [tool] = opts.request.tools;
  const tools = [{...tool,server_url:'https://one.invalid'}, {...tool,server_url:'https://two.invalid'}];
  for (const label of ['other','project']) {
    tools[0].server_label = label;
    const build = () => responseMcpDecisions({...reply,tools}, [no], {...opts,request:{...opts.request,tools}});
    if (label === 'other') build();
    else assert.throws(build, /duplicate MCP label/);
  }
  for (const request of [{input:false}, {input:[null]}, {input:[{}]}, {input:'read',tools:{}},
    {input:[{id:'x/y'}]}, {input:[{type:'item_reference',id:'a',extra:true}]}, {instructions:'read'},
    {instructions:false}, {agent:false}, {session:false}, {input:'go',previous_response_id:'x/y'},
    {input:'read',conversation:{id:'x/y'}}]) {
    assert.throws(() => responseMcpDecisions({...reply,instructions:'read'}, [no], {...opts,request}),
      ResponseStreamProtocolError);
  }
});

test('MCP decision source checks compaction envelope and visible ID', () => {
  const { reply, no } = proposals();
  const build = (encrypted_content, attrs = {}) => responseMcpDecisions(reply, [no], {
    responseId:'r', request:{input:[{type:'compaction',encrypted_content,...attrs}]} });
  const valid = 'q4tc1:prior:q4t1:opaque';
  for (const attrs of [{}, {id:null}, {id:'prior'}]) {
    assert.deepEqual(build(valid, attrs).input, [{...approvalFixture().decision,approve:false}]);
  }
  for (const bad of [true, 1, {id:'x'}, [], ['x'], '', 'data', 'q4tc1:key:q4t1:',
    'q4tc1:x/y:q4t1:data', 'q4tc1:a:q4t1:data']) {
    assert.throws(() => build(bad), ResponseStreamProtocolError);
  }
  assert.throws(() => build(valid, {id:'other'}), ResponseStreamProtocolError);
});

test('mixed results and MCP decisions preserve submitted order and exact choice', () => {
  const {reply,opts,no,second} = proposals();
  const {decision} = approvalFixture();
  const [server] = opts.request.tools;
  server.server_url = 'https://project.invalid/mcp';
  opts.request.tools.push({type:'function',name:'rev',output_schema:{type:'integer'}});
  reply.output.push({type:'function_call',id:'fn',call_id:'release',name:'rev',arguments:'{}'});
  no.reason = '拒绝';
  opts.mcpDecisions = [no,{proposal:{...second},approve:true,reason:null}];
  const result = {type:'function_call_output',call_id:'release',output:'794'};
  const allow = {...decision,approval_request_id:'b',request_id:'b',reason:null,id:null};
  const deny = {...decision,approve:false,reason:'拒绝'};
  const body = {previous_response_id:'r',tools:[{...server}],input:[allow,result,deny]};
  const check = (submitted,extra) =>
    verifiedResponseToolSubmission(reply,new Map([['release','794']]),submitted,{...opts,...extra});
  const verified = check(body);
  assert.deepEqual(verified,body);
  verified.input[0].approve = false;
  assert.equal(allow.approve,true);
  const implicit = {...body,input:[allow,{...result,call_id:null},deny]};
  const submissionTargets = {call_ids:['release']};
  assert.deepEqual(check(implicit,{submissionTargets}),implicit);
  assert.throws(() => check(implicit,{submissionTargets:{call_ids:['b','release','a']}}),ResponseStreamProtocolError);
  assert.throws(() => check({...implicit,submissionTargets},{submissionTargets}),ResponseStreamProtocolError);
  for (const patch of [{approve:1}, {approve:false}, {approval_request_id:'a'}, {request_id:'a'},
    {reason:''}, {extra:true}, {id:'issued'}, {approval_request_id:[]}]) {
    assert.throws(() => check({...body,input:[{...allow,...patch},result,deny]}),ResponseStreamProtocolError);
  }
  for (const input of [[allow,result], [deny,result,deny], [allow,deny], [allow,result,{...deny,approve:true}],
    [allow,{...result,output:'795'},deny], [allow,{...result,call_id:'a'},deny]]) {
    assert.throws(() => check({...body,input}),ResponseStreamProtocolError);
  }
  assert.throws(() => check(body,{mcpDecisions:undefined}),ResponseStreamProtocolError);
  assert.throws(() => verifiedResponseToolSubmission(reply,new Map(),{...body,input:[allow,deny]},opts),
    ResponseStreamProtocolError);
  assert.throws(() => verifiedResponseToolSubmission(reply,new Map(),{...body,input:[allow,deny]},
    {...opts,confirmedCallIds:['release']}), /synchronous/);
  assert.throws(() => check({items:body.input},{conversationId:'c'}),ResponseStreamProtocolError);
});

test('MCP approval submissions cover possible program and direct callers', () => {
  const {reply, opts, no} = proposals();
  const dual = {type:'mcp',server_label:'project',server_url:'https://project.invalid',
    allowed_callers:['programmatic','direct']};
  const only = {...dual,allowed_callers:['programmatic']}, direct = {...dual,allowed_callers:['direct']};
  const program = {type:'programmatic_tool_calling'};
  reply.output.pop();
  reply.output.splice(1,0,{type:'program',id:'p',call_id:'p1',code:'pass',fingerprint:'fp'});
  opts.mcpDecisions = [no];
  const check = tools => {
    const body = {previous_response_id:'r',tools,input:[{...approvalFixture().decision,approve:false}]};
    assert.deepEqual(verifiedResponseToolSubmission(reply,new Map(),body,opts),body);
  };
  Object.assign(opts.request,{tools:[program,dual],parallel_tool_calls:false,tool_choice:program});
  check([]);
  check([only]);
  assert.throws(() => check([direct]),ResponseStreamProtocolError);
  opts.request.parallel_tool_calls = true;
  check([only]);
  delete opts.request.tool_choice;
  check([dual]);
  for (const tools of [[],[only],[direct]]) assert.throws(() => check(tools),ResponseStreamProtocolError);
});

test('MCP approval submissions require activation and compatible hidden hints', () => {
  const {reply, opts, no} = proposals();
  const server = {type:'mcp',server_label:'project',tunnel_id:'t'};
  const deferred = {...server,defer_loading:true};
  opts.mcpDecisions = [no];
  const check = (...tools) => {
    const body = {previous_response_id:'r',tools,input:[{...approvalFixture().decision,approve:false}]};
    assert.deepEqual(verifiedResponseToolSubmission(reply,new Map(),body,opts),body);
  };
  opts.request.tools = [server];
  assert.throws(() => check(deferred),ResponseStreamProtocolError);
  opts.request.tools = [{type:'tool_search'},deferred];
  reply.output.unshift(
    {type:'tool_search_call',id:'ts',execution:'server',call_id:null,status:'completed',
      arguments:{paths:['project']}},
    {type:'tool_search_output',id:'tso',execution:'server',call_id:null,status:'completed',tools:[deferred]});
  check(deferred);
  check();
  assert.throws(() => check({...server,tunnel_id:'other'}),ResponseStreamProtocolError);
  opts.request.previous_response_id = reply.previous_response_id = 'old';
  reply.output = reply.output.slice(3);
  for (const flag of [true,false]) {
    const previous = {...server,allowed_tools:{read_only:flag}};
    opts.request.tools = [previous];
    check(previous);
    check(server);
    assert.throws(() => check({...server,allowed_tools:{read_only:!flag}}),ResponseStreamProtocolError);
  }
});

test('decision-only tool submissions bind the original target', () => {
  const {reply,opts,no} = proposals();
  const {decision} = approvalFixture();
  for (const target of [{server_url:'https://project.invalid'}, {tunnel_id:'tunnel'}, {connector_id:'c'}]) {
    const server = {type:'mcp',server_label:'project',...target};
    opts.request.tools = [server];
    opts.mcpDecisions = [no];
    const body = {previous_response_id:'r',tools:[{...server}],input:[{...decision,approve:false}]};
    const check = patch => verifiedResponseToolSubmission(reply,new Map(),{...body,...patch},opts);
    assert.deepEqual(check(),body);
    for (const tools of [null, [], [server,server], [{...server,server_label:'other'}],
      [{...server,server_url:'https://another.invalid'}], [{...server,allowed_tools:['x']}],
      [{...server,allowed_callers:['programmatic']}]]) {
      assert.throws(() => check({tools}),ResponseStreamProtocolError);
    }
    for (const patch of [{previous_response_id:'other'}, {mcpApprovalRequests:[]}, {max_tool_calls:0},
      {input:[{...body.input[0],reason:null}]}]) {
      assert.throws(() => check(patch),ResponseStreamProtocolError);
    }
    for (const eol of ['\r','\n','\u2028','\u2029']) {
      opts.request.input = [{type:'compaction',encrypted_content:'q4tc1:z:q4t1:'+eol+'x'}];
      assert.throws(() => check(),ResponseStreamProtocolError);
    }
    opts.request.input = 'read';
  }
});

test('prior turn cannot leave a receipted MCP proposal pending', () => {
  const { reply, opts, no } = proposals();
  const { call, decision } = approvalFixture();
  opts.request.previous_response_id = reply.previous_response_id = 'p';
  for (const order of [[call,...reply.output],[...reply.output,call]]) {
    for (const status of ['completed','failed']) {
      assert.throws(() => readResponseResource({...reply,output:order,status}, opts), /already has a receipt/);
    }
    const output = order.map(i => i === call ? {...i,approval_request_id:'other'} : i);
    assert.deepEqual(responseMcpDecisions({...reply,output}, [no], opts).input, [{...decision,approve:false}]);
  }
});

test('MCP decisions require an exact review and a completed turn', () => {
  const { reply, opts, no } = proposals();
  const { decision, call } = approvalFixture();
  const reject = (decisions, resource = reply, overrides = {}) =>
    assert.throws(() => responseMcpDecisions(resource, decisions, {...opts,...overrides}), ResponseStreamProtocolError);
  for (const patch of [{id:'b'}, {id:'z'}, {id:[]}, {name:'other'}, {server_label:'other'},
    {arguments:'{"line": 1}'}, {type:'mcp_call'}, {extra:1}]) {
    reject([{...no,proposal:{...no.proposal,...patch}}]);
  }
  for (const bad of [[], null, [no, no], Array(65).fill(no), [{proposal:no.proposal}], [{...no,id:'b'}],
    [{...no,approve:0}], [{...no,approve:'false'}], [{...no,reason:false}], [{...no,reason:undefined}],
    [{...no,reason:'💡'.repeat(16384)+'.'}], [{...no,reason:'\ud800'}],
    [Object.assign(Object.create({approve:true}), {proposal:no.proposal})]]) reject(bad);
  reject([no], reply, {responseId:'wrong'});
  reject([no], reply, {request:{}});
  reject([no], reply, {request:{...opts.request,input:[decision]}});
  reject([no], {...reply,status:'incomplete'});
  reject([no], {...reply,output:[...reply.output,no.proposal]});
  reject([no], {...reply,output:[...reply.output,call]});
});

test('local catalog history cannot issue an approval', () => {
  const { proposal, decision, request, response } = approvalFixture();
  request.input = [proposal, { id: 'decision' }];
  const options = { request, toolHistory: { referenced_items: [{ ...decision, id: 'decision' }] } };
  assert.throws(() => readResponseResource(response, options), ResponseStreamProtocolError);
  readResponseResource({ ...response, output: [] }, options);
});

test('MCP approval binds the proposal and requires exactly one receipt', () => {
  const { request, call, read, decision, response } = approvalFixture();
  read(call);
  request.tools.push({ type: 'mcp', server_label: 'other' });
  for (const patch of [{ name: 'other' }, { server_label: 'other' }, { arguments: '{"line":2}' },
    { arguments: '{"line": 1}' }, { status: 'incomplete', output: null }, { status: 'in_progress', output: null }]) {
    assert.throws(() => read({ ...call, ...patch }), ResponseStreamProtocolError);
  }
  assert.throws(() => read(call, { ...call, id: 'copy' }), ResponseStreamProtocolError);
  assert.throws(() => read(), ResponseStreamProtocolError);
  const body = { previous_response_id: 'prev', input: [decision] };
  const saved = { ...response, previous_response_id: 'prev', output: [] };
  assert.throws(() => readResponseResource(saved, { request: body }), ResponseStreamProtocolError);
  readResponseResource({ ...saved, status: 'failed' }, { request: body });
  readResponseResource(saved, { request: { ...body, prompt_cache_options: { prewarm: true } } });
});

test('MCP approval decisions after a sealed window are unambiguous', () => {
  const { request, proposal, decision, read, call } = approvalFixture();
  for (const patch of [{ approve: 1 }, { approve: 'false' }, { approve: null },
    { request_id: 'other' }, { request_id: null }]) {
    request.input = [{ ...decision, ...patch }];
    assert.throws(() => read(call), ResponseStreamProtocolError);
  }
  request.input = [decision, { ...decision, request_id: 'a' }];
  assert.throws(() => read(call), ResponseStreamProtocolError);
  request.input = [proposal, decision, { type: 'compaction', encrypted_content: 'sealed', id: 's' }];
  read();
  request.input.push({ ...decision, request_id: 'a' }, { type: 'item_reference', id: 'hidden' });
  read(call);
  assert.throws(() => read(), ResponseStreamProtocolError);
});

test('MCP approval denial differs from a failed execution, matched by approval ID', () => {
  const { request, decision, read, call } = approvalFixture();
  request.input.push({ ...decision, approval_request_id: 'b', approve: false });
  const denial = { type: 'mcp_tool_execution_error', content: { code: 'mcp_approval_denied' } };
  const denied = { ...call, id: 'n', status: 'failed', output: null, approval_request_id: 'b', error: denial };
  read(denied, call);
  read(call, { ...denied, error: JSON.stringify({ ...denial, content: { code: 'denied' } }) });
  for (const error of [{ type: 'http_error', code: 503, message: 'offline' },
    { ...denial, content: { code: 'mcp_result_unknown' } }]) {
    read({ ...call, status: 'failed', output: null, error }, denied);
    assert.throws(() => read(call, { ...denied, error }), ResponseStreamProtocolError);
  }
  assert.throws(() => read({ ...call, status: 'failed', output: null, error: denial }, denied), ResponseStreamProtocolError);
  assert.throws(() => read(call), ResponseStreamProtocolError);
});

test('MCP approval interruption is diagnostic, conflicting argument end prevents a lookup', async () => {
  const { call, response, request, read } = approvalFixture();
  const partial = { ...call, status: 'incomplete', output: null };
  const item = { ...response, status: 'incomplete', output: [partial] };
  const events = [
    { type: 'response.created', response: { id: 'r' } },
    { type: 'response.output_item.added', output_index: 0, item: { ...partial, status: 'in_progress' } },
    { type: 'response.mcp_call.in_progress', output_index: 0, item_id: 'm' },
    { type: 'response.mcp_call_arguments.done', output_index: 0, item_id: 'm', arguments: call.arguments },
    { type: 'response.output_item.done', output_index: 0, item: partial },
    { type: 'response.incomplete', response: item },
  ].map((event, sequence_number) => ({ ...event, sequence_number }));
  assert.equal(await readResponseTerminal(events, { request }), item);
  assert.deepEqual(responseClientCalls(item, { request }), []);
  assert.throws(() => read(partial), ResponseStreamProtocolError);
  events[3].arguments = '{"line":2}';
  await assert.rejects(readResponseTerminal(events.slice(0, 4), { request,
    retrieveStored() { assert.fail('unexpected GET'); } }), ResponseStreamProtocolError);
});

test('MCP receipt survives a later failure', async () => {
  const { call, proposal, request, response } = approvalFixture();
  for (const status of ['failed', 'incomplete', 'cancelled']) {
    const read = (output, cursor) => {
      const saved = { ...response, status, output };
      const frames = [{ type: 'response.output_item.done', sequence_number: 5, output_index: 0, item: call }];
      if (status !== 'cancelled') frames.push({ type: 'response.' + status, response: saved, sequence_number: 6 });
      return readResponseTerminal(frames, { request, cursor, retrieveStored: () => saved });
    };
    assert.equal((await read([call], new ResponseStreamCursor('r', 4))).status, status);
    for (const output of [[], [proposal], [{ ...call, output: 'other' }], [{ ...call, approval_request_id: 'other' }],
      [call, { ...call, id: 'copy' }]]) {
      const cursor = new ResponseStreamCursor('r', 4);
      await assert.rejects(read(output, cursor), ResponseStreamProtocolError);
      assert.deepEqual([cursor.sequence_number, cursor.terminal], [4, false]);
    }
  }
});

test('MCP argument fragment can end without invocation', async () => {
  const { call, response, request } = approvalFixture();
  const item = { ...call, arguments: '{"line":', output: null, status: 'incomplete' };
  const start = { ...item, status: 'in_progress', arguments: '' };
  const frames = [
    { type: 'response.created', response: { id: 'r' } },
    { type: 'response.output_item.added', output_index: 0, item: start },
    { type: 'response.mcp_call.in_progress', output_index: 0, item_id: 'm' },
    { type: 'response.mcp_call_arguments.delta', output_index: 0, item_id: 'm', delta: item.arguments },
    { type: 'response.output_item.done', output_index: 0, item },
  ].map((event, sequence_number) => ({ ...event, sequence_number }));
  const saved = { ...response, status: 'failed', output: [item] };
  const read = () => readResponseTerminal(frames, { request, retrieveStored: () => saved });
  assert.equal(await read(), saved);
  frames[3].delta = '{"other":';
  await assert.rejects(read(), ResponseStreamProtocolError);
  for (const status of ['calling', 'in_progress', 'incomplete']) {
    saved.output = [{ ...call, status, output: null }];
    assert.equal(readResponseResource(saved, { request }), saved);
    saved.output[0].output = 'unexpected';
    assert.throws(() => readResponseResource(saved, { request }), ResponseStreamProtocolError);
  }
});

test('MCP approval requests are local options for stored history', () => {
  const { decision, proposal, call, response, request } = approvalFixture();
  const body = { previous_response_id: 'prev', input: [decision] };
  const saved = { ...response, previous_response_id: 'prev' };
  const options = { request: body, mcpApprovalRequests: [proposal] };
  assert.equal(readResponseResource(saved, options), saved);
  assert.deepEqual(responseClientCalls(saved, options), []);
  for (const items of [[], [proposal, proposal], [call], [{ ...proposal, id: 'stale' }],
    [{ ...proposal, arguments: '[]' }], [{ ...proposal, name: 'other' }]]) {
    assert.throws(() => readResponseResource(saved, { ...options, mcpApprovalRequests: items }),
      ResponseStreamProtocolError);
  }
  assert.throws(() => readResponseResource(response, { request,
    mcpApprovalRequests: [{ ...proposal, server_label: 'other' }] }), ResponseStreamProtocolError);
});

test('a marked lookup keeps the local MCP proposal from before the SDK request', async () => {
  const { decision, proposal, call, response } = approvalFixture();
  const body = {previous_response_id:'prev',input:[decision]};
  for (const matching of [true,false]) {
    const local = {...proposal};
    const saved = {...response,id:'resp_mcp',previous_response_id:'prev',store:true,metadata:{},background:false,
      output:[matching ? call : {...call,arguments:'{"line":2}'}]};
    const client = {responses:{create: async request => {
      assert.deepEqual(request,{...body,q4t_replay_only:true});
      local.arguments = '{"line":2}';
      return saved;
    }}};
    const pending = recoverStoredResponse(client, body, {...lookup,mcpApprovalRequests:[local]});
    if (matching) assert.equal(await pending,saved);
    else await assert.rejects(pending,ResponseStreamProtocolError);
  }
});

test('MCP approval snapshots survive mutation and reject a bad prefix before GET', async () => {
  const { proposal, decision, response, request, call } = approvalFixture();
  request.input = [decision];
  request.previous_response_id = response.previous_response_id = 'prev';
  const cursor = new ResponseStreamCursor();
  const event = { type: 'response.created', sequence_number: 0, response: { id: 'r' } };
  const options = { cursor, request, mcpApprovalRequests: [proposal] };
  const original = proposal.arguments;
  await assert.rejects(readResponseTerminal([event], { ...options, retrieveStored() {
    proposal.arguments = call.arguments = '{"line":2}';
    return response;
  } }), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 0);
  await assert.rejects(readResponseTerminal([], { ...options,
    retrieveStored() { assert.fail('unexpected GET'); } }), /tool settings changed/);
  proposal.arguments = call.arguments = original;
  const change = { type: 'response.output_item.added', sequence_number: 1, output_index: 0,
    item: { ...call, name: 'other', status: 'in_progress', output: null } };
  await assert.rejects(readResponseTerminal([change], { ...options,
    retrieveStored() { assert.fail('unexpected GET'); } }), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 0);
  request.input = [proposal, decision];
  await assert.rejects(readResponseTerminal([], { ...options,
    retrieveStored() { assert.fail('unexpected GET'); } }), /tool settings changed/);
  request.input = [decision];
  assert.equal(await readResponseTerminal([], { ...options,
    retrieveStored() { decision.approve = false; return response; } }), response);
});

function hostedFixture() {
  const file = { type: 'file_search_call', id: 'fs_a', status: 'completed', queries: ['q'], results: null };
  const web = { type: 'web_search_call', id: 'ws_a', status: 'completed',
    action: { type: 'search', query: 'q', queries: ['q'] } };
  const request = { max_tool_calls: 1 };
  const response = { object: 'response', id: 'r', status: 'completed', max_tool_calls: 64, output: [file, web] };
  function read(...items) {
    response.output = items;
    return readResponseResource(response, { request });
  }
  return { file, web, request, response, read };
}

test('interruption preserves search selection, status and charged work', () => {
  const {file, web, request, response, read} = hostedFixture();
  for (const status of ['cancelled', 'failed', 'incomplete']) {
    response.status = status;
    request.tool_choice = 'auto';
    for (const search of [file, web]) {
      const second = {...search, id: 'next'};
      assert.equal(read(search, {...second, status: 'incomplete'}), response);
      for (const other of ['completed', 'failed', null, 'in_progress', 'searching']) {
        assert.throws(() => read(search, {...second, status: other}), ResponseStreamProtocolError);
      }
    }
    request.tool_choice = 'none';
    assert.throws(() => read(file), /Hosted call/);
  }
});

test('interrupted interpreter respects the open program and budget', () => {
  const {request, response, read} = hostedFixture();
  const run = {type:'program', id:'p', call_id:'run', code:'run()', fingerprint:'seal'};
  const child = {type:'code_interpreter_call', id:'ci_p_'+'a'.repeat(56), status:'completed',
    container_id:'box', code:'pass', outputs:null};
  const program = {type:'programmatic_tool_calling'};
  const tools = [program, {type:'code_interpreter', allowed_callers:['programmatic']}];
  response.status = 'cancelled';
  Object.assign(request, {input:'go', tools, tool_choice:program, max_tool_calls:2});
  assert.equal(read(run, child), response);
  assert.throws(() => read(child), /Hosted call/);
  assert.throws(() => read(run, {...child, id:'ci_direct'}), /Hosted call/);
  for (const result of [child, {...child, status:'incomplete'}]) {
    for (const [input, output] of [['go', [run, result]], [[run], [result]]]) {
      Object.assign(request, {input, max_tool_calls:2});
      assert.equal(read(...output), response);
      request.max_tool_calls = 1;
      assert.throws(() => read(...output), /budget/);
    }
  }
  Object.assign(request, {input:[run], max_tool_calls:2});
  tools[1].container = 'other';
  assert.throws(() => read(child), /container/);
  request.input = [{type:'additional_tools', tools:[{...tools[1], container:{type:'auto'}}]}, run];
  assert.equal(read(child), response);
  request.input = [run];
  Object.assign(tools[1], {container:'box', allowed_callers:['direct']});
  assert.throws(() => read(child), /Hosted call/);
  Object.assign(request, {tools:[], tool_choice:'none'});
  assert.equal(read(child), response);
});

test('forced program does not open direct dispatch after resume', () => {
  const { request, response, read } = hostedFixture();
  const choice = { type: 'programmatic_tool_calling' };
  const tool = { type: 'function', name: 'read', allowed_callers: ['direct', 'programmatic'] };
  const direct = { type: 'function_call', id: 'f', call_id: 'c', name: 'read', arguments: '{}' };
  const parent = { type: 'program', id: 'p', call_id: 'run', code: 'run()', fingerprint: 'seal' };
  const child = { ...direct, caller: { type: 'program', caller_id: 'run' } };
  const end = { type: 'program_output', id: 'po', call_id: 'run', status: 'completed', result: 'ok' };
  Object.assign(request, { input: 'run', tools: [choice, tool], tool_choice: choice });
  assert.equal(read(parent, child), response);
  assert.equal(read(parent, end), response);
  for (const items of [[direct], [parent, end, direct], [parent, end, child]]) {
    assert.throws(() => read(...items), ResponseStreamProtocolError);
  }
  request.input = [parent];
  assert.throws(() => read(end, direct), /conflicts/);
  request.tool_choice = { type: 'allowed_tools', mode: 'auto', tools: [choice, tool] };
  assert.throws(() => read(end,direct), /tool choice selector/);
  request.tool_choice.tools[1] = {type:'function',name:'read'};
  assert.equal(read(end, direct), response);
  request.tool_choice = 'none';
  assert.equal(read(child), response);
});

test('selector failure on lookup preserves only progress', async () => {
  const { file, request, response } = hostedFixture();
  request.tool_choice = { type: 'programmatic_tool_calling' };
  response.output = [file];
  const events = [
    { type: 'response.created', response: { id: 'r' }, sequence_number: 0 },
    { type: 'response.in_progress', response: { id: 'r' }, sequence_number: 1 },
    { type: 'response.output_item.added', item: { ...file, status: 'in_progress', queries: [] },
      output_index: 0, sequence_number: 2 },
  ];
  for (const count of [2, 3]) {
    const cursor = new ResponseStreamCursor('r');
    await assert.rejects(readResponseTerminal(events.slice(0, count),
      { cursor, request, retrieveStored: () => response }), /Hosted call/);
    assert.equal(cursor.sequence_number, 1);
  }
});

test('hosted selection checks callers and web aliases', () => {
  const { file, web, request, response, read } = hostedFixture();
  for (const type of ['web_search', 'web_search_2025_08_26', 'web_search_preview',
    'web_search_preview_2025_03_11']) {
    request.tool_choice = { type };
    assert.equal(read(web), response);
    assert.throws(() => read(file), /Hosted call/);
  }
  const program = { type: 'programmatic_tool_calling' };
  const run = { type: 'program', id: 'p', call_id: 'run', code: 'run()', fingerprint: 'seal' };
  const shell = { type: 'shell_call', id: 's', call_id: 'c', status: 'completed',
    action: { commands: ['pwd'] }, environment: { type: 'local' } };
  const python = { type: 'code_interpreter_call', id: 'ci_p_' + '1'.repeat(56), status: 'completed',
    container_id: 'box', code: 'pass', outputs: null };
  const tools = [program, { type: 'shell', allowed_callers: ['direct', 'programmatic'] },
    { type: 'code_interpreter', allowed_callers: ['programmatic'] }];
  Object.assign(request, { input: 'go', max_tool_calls: 2, tools, tool_choice: program });
  const child = { ...shell, caller: { type: 'program', caller_id: 'run' } };
  // Omitted environment selects a hosted workspace, even for program children.
  assert.throws(() => read(run, child), ResponseStreamProtocolError);
  tools[1].environment = { type: 'local' };
  assert.equal(read(run, child), response);
  assert.equal(read(run, python), response);
  for (const items of [[run, shell], [child], [python], [run, { ...python, id: 'ci_direct' }],
    [run, { ...shell, caller: { type: 'direct', caller_id: 'run' } }]]) {
    assert.throws(() => read(...items), ResponseStreamProtocolError);
  }
  tools[1].allowed_callers = tools[2].allowed_callers = ['direct'];
  for (const item of [child, python]) assert.throws(() => read(run, item), ResponseStreamProtocolError);
});

test('structured turns distinguish hosted work from client waits', () => {
  const { file, web, request, response, read } = hostedFixture();
  request.max_tool_calls = 3;
  request.text = { format: { type: 'json_object' } };
  const search = { type: 'tool_search_call', id: 's', execution: 'client', call_id: 'client',
    arguments: {}, status: 'completed' };
  const shell = { type: 'shell_call', id: 'sh', call_id: 'c', status: 'completed',
    action: { commands: ['pwd'] }, environment: { type: 'local' } };
  const approval = { type: 'mcp_approval_request', id: 'a', server_label: 'docs',
    name: 'read', arguments: '{}' };
  const answer = structuredFixture('{}').response.output[0];
  for (const wait of [search, shell, approval]) {
    assert.equal(read(file, wait), response);
    assert.throws(() => read(file, wait, answer), /conflicts with client action/);
  }
  for (const act of ['patch', 'local']) {
    const fixture = actions();
    fixture.request.text = request.text;
    assert.throws(() => readResponseResource(fixture.response(fixture[act],answer),
      {request:fixture.request}), /conflicts with client action/);
  }
  assert.throws(() => read(file, { ...approval, arguments: '{"x":1,"x":2}' }), /MCP arguments JSON/);
  const hosted = { ...shell, environment: { type: 'container_reference', container_id: 'box' } };
  const receipt = { type: 'shell_call_output', id: 'o', call_id: 'c', status: 'completed',
    output: [{ stdout: 'ok', stderr: '', outcome: { type: 'exit', exit_code: 0 } }] };
  const program = { type: 'program', id: 'p', call_id: 'p1', code: 'pass', fingerprint: 'fp' };
  const end = { type: 'program_output', id: 'po', call_id: 'p1', status: 'completed', result: '{}' };
  assert.equal(read(hosted, receipt, answer), response);
  assert.equal(read(program, end, answer), response);
  for (const items of [[file], [web], [hosted, receipt], [program, end], [{ ...search, status: 'incomplete' }]]) {
    assert.throws(() => read(...items), /Missing or ambiguous/);
  }
  response.status = 'incomplete';
  assert.equal(read(file), response);
});

test('native limit is shared across hosted tools and discovery, excluding direct calls', () => {
  const { file, web, response, read } = hostedFixture();
  const search = { type: 'tool_search_call', id: 's', execution: 'client', call_id: 'client',
    arguments: {}, status: 'completed' };
  for (const other of [web, search]) {
    assert.throws(() => read(file, other), /budget/);
    assert.equal(read(file, { ...other, status: 'incomplete' }), response);
  }
  const direct = { type: 'function_call', id: 'f', name: 'read', arguments: '{}', call_id: 'direct' };
  assert.equal(read(file, direct, { ...direct, id: 'f2', call_id: 'd2' }), response);
});

test('limits follow native JSON integer rules', () => {
  const { file, request, response, read } = hostedFixture();
  for (const bad of [0, -1, true, '1', 1.5, 2 ** 31, NaN]) {
    request.max_tool_calls = bad;
    assert.throws(() => read(file), /limit/);
  }
  for (const ok of [1.0, null, 2 ** 31 - 1]) {
    request.max_tool_calls = ok;
    assert.equal(read(file), response);
  }
});

test('program parent counts once and only the exact exhaustion receipt is skipped', () => {
  const { file, response, read } = hostedFixture();
  const parent = { type: 'program', id: 'p', call_id: 'c', code: 'pass', fingerprint: 'fp' };
  const result = { type: 'program_output', id: 'o', call_id: 'c', status: 'completed', result: '{}' };
  assert.equal(read(parent, result), response);
  const skipped = { ...result, status: 'incomplete', result: '{"error":"program_call_budget_exhausted"}' };
  assert.equal(read(file, parent, skipped), response);
  for (const other of [result, { ...skipped, status: 'completed' }, { ...skipped, result: '{}' }]) {
    assert.throws(() => read(file, parent, other), /budget/);
  }
});

test('agent receipts cannot be reassigned or recounted', () => {
  const { file, response, read } = hostedFixture();
  const ident = { call_id: 'c', agent: { agent_name: 'main' }, action: 'wait_agent' };
  const call = { ...ident, type: 'multi_agent_call', id: 'a', arguments: '{"target":"main/reader"}' };
  const part = { type: 'output_text', text: '{"agent_name":"main/reader","parent":"main","status":"interrupted"}' };
  const result = { ...ident, type: 'multi_agent_call_output', id: 'b', output: [part] };
  assert.equal(read(call, result), response);
  for (const items of [[call], [result], [call, { ...result, action: 'send_input' }],
    [call, result, { ...result, id: 'd' }], [file, call, result]]) {
    assert.throws(() => read(...items), ResponseStreamProtocolError);
  }
  part.text = '{"error":"tool_call_budget_exhausted"}';
  assert.equal(read(file, call, result), response);
});

test('local and hosted shell receipts', () => {
  const { file, response, read, request } = hostedFixture();
  const local = { type: 'shell_call', id: 's', call_id: 'c', status: 'completed',
    action: { commands: ['pwd'] }, environment: { type: 'local' } };
  const hosted = { ...local, environment: { type: 'container_reference', container_id: 'box' } };
  const result = { type: 'shell_call_output', id: 'o', call_id: 'c', status: 'completed',
    output: [{ stdout: 'ok', stderr: '', outcome: { type: 'exit', exit_code: 0 } }] };
  assert.equal(read(file, local), response);
  assert.equal(read(hosted, result), response);
  for (const items of [[hosted], [local, result], [hosted, { ...result, call_id: 'b' }],
    [result, { ...result, id: 'again' }], [file, hosted, result]]) {
    assert.throws(() => read(...items), ResponseStreamProtocolError);
  }
  request.max_tool_calls = 3;
  assert.throws(() => read(hosted, { ...result, caller: { type: 'program', caller_id: 'other' } }), /pairing/);
});

test('limit is pinned before iteration and retrieval holds the public cursor', async () => {
  const { file, request, response } = hostedFixture();
  async function* events() {
    request.max_tool_calls = 2;
    yield { type: 'response.created', sequence_number: 0, response: { id: 'r' } };
    yield { type: 'response.output_item.added', sequence_number: 1, output_index: 0,
      item: { ...file, status: 'in_progress', queries: [] } };
  }
  const cursor = new ResponseStreamCursor('r');
  await assert.rejects(readResponseTerminal(events(), { cursor, request, retrieveStored: () => response }), /budget/);
  assert.equal(cursor.sequence_number, 0);
});

test('MCP directory filters, history and approvals', () => {
  const { request, response, read } = hostedFixture();
  const tool = { name: 'read', input_schema: { type: 'object' } };
  const listing = { type: 'mcp_list_tools', server_label: 'docs', id: 'l', tools: [tool] };
  request.tools = [{ type: 'mcp', server_label: 'docs', require_approval: 'never',
    allowed_tools: { tool_names: ['read'], read_only: false } }];
  request.input = 'query';
  const call = { type: 'mcp_call', server_label: 'docs', id: 'm', status: 'completed',
    name: 'read', arguments: '{}', output: 'project record' };
  // Listings are free and missing readOnlyHint means false.
  assert.equal(read(listing, call), response);
  for (const bad of [
    { tools: [tool, tool] }, { error: 'offline' }, { tools: [] }, { server_label: 'other' },
    { tools: [{ ...tool, input_schema: {} }] }, { tools: [{ ...tool, annotations: { readOnlyHint: true } }] },
    { tools: [{ ...tool, annotations: { openWorldHint: 1 } }] },
  ]) assert.throws(() => read({ ...listing, ...bad }, call), ResponseStreamProtocolError);
  for (const bad of [call, { ...call, approval_request_id: 'unknown' }]) {
    assert.throws(() => read(bad), ResponseStreamProtocolError);
  }
  request.input = [listing];
  assert.equal(read(call), response);
  for (const args of ['[]', '{"x":1,"x":2}']) {
    assert.throws(() => read({ ...call, arguments: args }), /MCP arguments/);
  }
  request.input = [{ type: 'mcp_approval_response', approval_request_id: 'a', approve: false }];
  const resumed = { ...call, approval_request_id: 'a' };
  const refusal = { type: 'mcp_tool_execution_error', content: { code: 'denied' } };
  assert.equal(read({ ...resumed, status: 'failed', output: null, error: refusal }), response);
  assert.throws(() => read(resumed), /approval/);
  request.input[0].approve = true;
  assert.equal(read({ ...listing, tools: [] }, resumed), response);
  assert.throws(() => read({ ...resumed, approval_request_id: 'b' }), /approval/);
});

test('check MCP declaration on the proposal and the receipt, preserving slim and null projections', () => {
  const remote = { type: 'mcp', server_label: 'docs' };
  const ask = { type: 'mcp_approval_request', server_label: 'docs', name: 'read', id: 'a', arguments: '{}' };
  const call = { ...ask, type: 'mcp_call', id: 'm', approval_request_id: 'a', status: 'completed', output: 'record' };
  const answer = { type: 'mcp_approval_response', approval_request_id: 'a', approve: true };
  for (const [item, params] of [[ask, {}], [call, { input: [ask, answer], tool_choice: 'none' }]]) {
    const resource = { object: 'response', id: 'r', status: 'completed', output: [item] };
    const request = { ...params, tools: [remote] };
    assert.equal(readResponseResource(resource, { request }), resource);
    const echo = { ...remote, allowed_tools: null, allowed_callers: null, require_approval: null };
    readResponseResource({ ...resource, tools: [echo] }, { request });
    assert.throws(() => readResponseResource({ ...resource, tools: [{ ...remote, require_approval: 'never' }] },
      { request }), /client tool declaration/);
  }
});

test('MCP selectors and approval precedence preserve program children', () => {
  const { request, response, read } = hostedFixture();
  const listing = { type: 'mcp_list_tools', id: 'l', server_label: 'docs',
    tools: [{ name: 'read', input_schema: { type: 'object' } }] };
  const proposal = { type: 'mcp_approval_request', id: 'a', server_label: 'docs', name: 'read', arguments: '{}' };
  const result = { ...proposal, type: 'mcp_call', id: 'm', status: 'completed', output: 'record' };
  const server = { type: 'mcp', server_label: 'docs' };
  const choice = { type: 'mcp', server_label: 'docs' };
  Object.assign(request, { input: 'query', tools: [server], tool_choice: choice });
  assert.equal(read(listing, proposal), response);
  assert.throws(() => read(listing, result), /approval mode/);
  const rule = { read_only: false, tool_names: ['read'] };
  server.require_approval = { never: rule };
  assert.equal(read(listing, result), response);
  assert.throws(() => read(listing, proposal), /approval mode/);
  server.require_approval.always = rule;
  assert.equal(read(listing, proposal), response);
  for (const selector of ['none', { ...choice, name: 'other' }, { ...choice, server_label: 'other' },
    { type: 'allowed_tools', mode: 'auto', tools: [{ ...choice, name: 'other' }] }]) {
    request.tool_choice = selector;
    assert.throws(() => read(listing, proposal), /selector/);
  }
  // The program can tighten approval for its own child.
  Object.assign(server, { allowed_callers: ['programmatic'], require_approval: 'never' });
  Object.assign(request, { max_tool_calls: 2, tool_choice: { type: 'programmatic_tool_calling' } });
  request.tools.push({ type: 'programmatic_tool_calling' });
  const program = { type: 'program', id: 'p', call_id: 'p1', code: 'pass', fingerprint: 'fp' };
  assert.equal(read(listing, program, proposal), response);
  assert.throws(() => read(listing, result), /selector/);
  assert.equal(read(listing, program, result), response);
  server.require_approval = 'always';
  for (const status of ['completed', 'incomplete', 'failed', 'cancelled']) {
    const saved = { ...response, status, output: [listing, program, result] };
    assert.throws(() => readResponseResource(saved, { request }), /program call/);
    assert.throws(() => readResponseResource(saved, {
      request: { input: 'query', tools: [server] } }), /Unexpected new program/);
    saved.output[2] = proposal;
    assert.equal(readResponseResource(saved, { request }), saved);
    saved.output.push({ type: 'message', id: 'a', role: 'assistant', status: 'completed', content: [] });
    assert.throws(() => readResponseResource(saved, { request }), /Duplicate output item ID/);
  }
});

test('direct MCP proposal while a program waits for a function', () => {
  const { response } = hostedFixture();
  const listing = { type: 'mcp_list_tools', id: 'l', server_label: 'docs',
    tools: [{ name: 'read', input_schema: { type: 'object' } }] };
  const program = { type: 'program', id: 'p', call_id: 'p1', code: 'pass', fingerprint: 'fp' };
  const waiting = { type: 'function_call', name: 'local', id: 'fc', call_id: 'local', arguments: '{}',
    status: 'completed', caller: { type: 'program', caller_id: 'p1' } };
  const proposal = { type: 'mcp_approval_request', id: 'a', server_label: 'docs', name: 'read', arguments: '{}' };
  const request = { input: 'query', parallel_tool_calls: true, tools: [
    { type: 'programmatic_tool_calling' },
    { type: 'function', name: 'local', allowed_callers: ['programmatic'] },
    { type: 'mcp', server_label: 'docs', allowed_callers: ['direct'], require_approval: 'always' }] };
  for (const status of ['completed', 'incomplete', 'failed', 'cancelled']) {
    const saved = { ...response, status, output: [listing, program, waiting, proposal] };
    assert.equal(readResponseResource(saved, { request }), saved);
    for (const patch of [{ parallel_tool_calls: false }, { tool_choice: { type: 'programmatic_tool_calling' } }]) {
      assert.throws(() => readResponseResource(saved, { request: { ...request, ...patch } }), ResponseStreamProtocolError);
    }
  }
});

test('MCP listing SSE failure and immutable done snapshot', async () => {
  const { request, response } = hostedFixture();
  const start = { type: 'mcp_list_tools', id: 'l', server_label: 'docs', tools: [] };
  const done = { ...start, error: 'offline' };
  response.output = [done];
  const events = [
    { type: 'response.created', response: { id: 'r' } },
    { type: 'response.output_item.added', item: start },
    { type: 'response.mcp_list_tools.in_progress', item_id: 'l' },
    { type: 'response.mcp_list_tools.failed', item_id: 'l' },
    { type: 'response.output_item.done', item: done },
    { type: 'response.completed', response },
  ];
  events.forEach((event, index) => {
    event.sequence_number = index;
    if (index > 0 && index < 5) event.output_index = 0;
  });
  assert.equal(await readResponseTerminal(events, { request }), response);
  events[3].type = 'response.mcp_list_tools.completed';
  await assert.rejects(readResponseTerminal(events, { request }), /phases/);
  delete done.error;
  const schema = { type: 'object', properties: { name: { const: false } } };
  done.tools = [{ name: 'read', input_schema: schema }];
  function* changed() {
    yield* events.slice(0, -1);
    schema.properties.name.const = 0;
    yield events.at(-1);
  }
  const cursor = new ResponseStreamCursor('r');
  await assert.rejects(readResponseTerminal(changed(), { cursor, request }), /snapshot/);
  assert.equal(cursor.sequence_number, 0);
});

test('MCP receipts keep a known failure distinct from a lost result', () => {
  const { response, read } = hostedFixture();
  const call = { type: 'mcp_call', id: 'm', server_label: 'docs', status: 'failed', name: 'list', arguments: '{}' };
  const error = { type: 'mcp_tool_execution_error', content: [{ type: 'text', text: 'missing' }] };
  const output = JSON.stringify({ content: error.content, isError: true });
  assert.equal(read({ ...call, output, error }), response);
  const lost = { type: 'mcp_tool_execution_error', content: { code: 'mcp_result_unknown' } };
  assert.equal(read({ ...call, error: lost }), response);
  for (const bad of [
    { output, error: lost }, { error }, { output: output.replace('missing', 'found'), error },
    { status: 'completed', output: 'ok', error: lost }, { status: 'completed' }, { error: 'not json' },
    { error: { type: 'http_error', code: 1, message: 'invalid' } },
  ]) assert.throws(() => read({ ...call, ...bad }), /MCP receipt/);
});

test('hosted input is checked across fragments, results and retrieval', async () => {
  const { request, response } = hostedFixture();
  const call = { type: 'mcp_call', id: 'm', status: 'completed', server_label: 'docs',
    name: 'list', arguments: '{}', output: 'project record' };
  response.output = [call];
  const events = [
    { type: 'response.created', response: { id: 'r' } },
    { type: 'response.output_item.added', item: { ...call, status: 'in_progress', arguments: '', output: null } },
    { type: 'response.mcp_call.in_progress', item_id: 'm' },
    { type: 'response.mcp_call_arguments.delta', item_id: 'm', delta: '{}' },
    { type: 'response.mcp_call_arguments.done', item_id: 'm', arguments: '{}' },
    { type: 'response.mcp_call.completed', item_id: 'm' },
    { type: 'response.output_item.done', item: { ...call } },
    { type: 'response.completed', response },
  ];
  events.forEach((event, index) => {
    event.sequence_number = index;
    if (index > 0 && index < 7) event.output_index = 0;
  });
  assert.equal(await readResponseTerminal(events, { request }), response);
  events[6].item.output = 'different record';
  for (const stream of [events, events.slice(0, 7)]) {
    const cursor = new ResponseStreamCursor('r');
    await assert.rejects(readResponseTerminal(stream, { cursor, request, retrieveStored: () => response }), /MCP receipt/);
    assert.equal(cursor.sequence_number, 0);
  }
  events[6].item.output = call.output;
  // A diagnostic can change even without an output body.
  const failed = structuredClone(events);
  failed[5].type = 'response.mcp_call.failed';
  const error = { type: 'http_error', code: 503, message: 'not available' };
  Object.assign(failed[6].item, { status: 'failed', output: null, error });
  failed[7].response.output[0] = structuredClone(failed[6].item);
  assert.equal(await readResponseTerminal(failed, { request }), failed[7].response);
  error.message = 'other error';
  await assert.rejects(readResponseTerminal(failed, { request }), /MCP receipt/);
  events[3].delta = '[]';
  for (const stream of [events, events.slice(0, 4)]) {
    const cursor = new ResponseStreamCursor('r');
    await assert.rejects(readResponseTerminal(stream, { cursor, request, retrieveStored: () => response }), /input/);
    assert.equal(cursor.sequence_number, 0);
  }
});

test('progress omissions differ from explicit null', async () => {
  const request = { model: 'q', previous_response_id: 'parent' };
  const result = { ...hostedFixture().response, ...request, output: [] };
  const events = [{ type: 'response.created', response: { id: 'r' } },
    { type: 'response.completed', response: result }];
  assert.equal(await readResponseTerminal(events, { request }), result);
  for (const key of Object.keys(request)) {
    events[0].response = { id: 'r', [key]: null };
    await assert.rejects(readResponseTerminal(events, { request }), /context/);
  }
});

function managedFixture() {
  const call = { type: 'function_call', id: 'agentskill_1', name: 'read_skill_file_2',
    call_id: 'c', status: 'completed', arguments: '{"skill":0}' };
  const receipt = { type: 'function_call_output', id: 'agentskill_2', name: call.name,
    call_id: 'c', status: 'completed', output: '{"path":"notes"}' };
  const response = { id: 'r', object: 'response', status: 'completed', output: [call, receipt] };
  const request = { session: 'test', parallel_tool_calls: false, max_tool_calls: 1 };
  return { call, receipt, response, request };
}

test('managed pairs are excluded from client calls even with a matching function name', () => {
  const { call, receipt, response, request } = managedFixture();
  const direct = { ...call, id: 'fc_1', call_id: 'client' };
  const custom = { type: 'custom_tool_call', name: 'edit', id: 'ctc_1', call_id: 'custom', input: 'text' };
  for (const item of [direct, custom]) {
    const mixed = { ...response, output: [call, receipt, item] };
    assert.deepEqual(responseClientCalls(mixed, { request }), [item]);
    assert.deepEqual(responseClientCalls({ ...mixed, status: 'incomplete' }), []);
  }
  assert.deepEqual(responseClientCalls(response, { request }), []);
  assert.equal(responseClientCalls({ ...response, output: [direct] })[0], direct);
  assert.throws(() => responseClientCalls(response, { request: { input: 'text', tools: [] } }),
    ResponseStreamProtocolError);
});

test('managed pairs require matching ownership, status and canonical skill variants', () => {
  const { call, receipt, response } = managedFixture();
  for (const patch of [{ call_id: 'other' }, { id: call.id }, { id: 'agentauto_1' }, { status: 'in_progress' },
    { caller: { type: 'direct' } }, { name: 'read_skill_file_02' }, { output: '{"x":1,"x":2}' }]) {
    assert.throws(() => responseClientCalls({ ...response, output: [call, { ...receipt, ...patch }] }),
      ResponseStreamProtocolError);
  }
  for (const output of [[call], [receipt], [receipt, call], [call, receipt, { ...call, id: 'fc_3' }]]) {
    assert.throws(() => readResponseResource({ ...response, output }), ResponseStreamProtocolError);
  }
});

test('managed pairs share the tool budget and cannot substitute for a structured answer', () => {
  const { call, receipt, response, request } = managedFixture();
  const next = { ...call, id: 'agentauto_3', name: 'manage_automation', call_id: 'other' };
  const result = { ...receipt, id: 'agentauto_4', name: 'manage_automation', call_id: 'other' };
  const both = { ...response, output: [call, receipt, next, result] };
  assert.throws(() => readResponseResource(both, { request }), /budget/);
  result.output = '{"error":"tool_call_budget_exhausted"}';
  assert.deepEqual(responseClientCalls(both, { request }), []);
  for (const options of [{ text: { format: { type: 'json_object' } } },
    { tool_choice: { type: 'function', name: call.name } }]) {
    assert.throws(() => readResponseResource(response, { request: { ...request, ...options } }),
      ResponseStreamProtocolError);
  }
});

test('interrupted managed pairs stay indivisible and never dispatch', () => {
  const { call, receipt, response, request } = managedFixture();
  const client = { ...call, id: 'fc', status: 'incomplete', arguments: '{' };
  const echo = { ...receipt, id: 'historical' };
  for (const status of ['failed', 'incomplete', 'cancelled']) {
    const original = { ...response, status };
    assert.deepEqual(responseClientCalls(original, { request }), []);
    const structured = { ...request, text: { format: { type: 'json_object' } } };
    assert.equal(responseStructuredText(original, { request: structured }), null);
    const other = { ...client, call_id: 'other' };
    for (const output of [[], [other], [call, receipt, other]]) {
      assert.deepEqual(responseClientCalls({ ...original, output }, { request }), []);
    }
    for (const output of [[call], [receipt], [receipt, call], [call, { ...receipt, call_id: 'changed' }],
      [call, { ...receipt, status: 'incomplete' }], [{ ...call, arguments: '[' }, receipt],
      [call, { ...receipt, output: '[]' }], [call, { ...receipt, name: 'read_skill_file' }],
      [call, other, receipt], [call, receipt, client], [client, call, receipt],
      [call, receipt, echo], [echo, call, receipt],
      [call, receipt, { ...call, id: 'agentskill_3' }, { ...receipt, id: 'agentskill_4' }]]) {
      assert.throws(() => readResponseResource({ ...original, output }, { request }), ResponseStreamProtocolError);
    }
    for (const body of [{ input: 'closed', tools: [] }, { ...request, input: [echo] }]) {
      assert.throws(() => readResponseResource(original, { request: body }), ResponseStreamProtocolError);
    }
  }
});

test('a managed event interval cannot reorder or split a published pair', async () => {
  const { response, request } = managedFixture();
  const saved = { ...response, status: 'failed' };
  const pair = saved.output.flatMap((item, index) => ['added', 'done'].map(edge =>
    ({ type: 'response.output_item.' + edge, output_index: index, item })));
  const last = { type: 'response.failed', response: saved };
  for (const indices of [[2, 3, 0, 1], [0, 2, 1, 3], [0, 1], [0, 1, 3]]) {
    const cursor = new ResponseStreamCursor('r', 1);
    const events = [...indices.map(i => pair[i]), last].map((x, i) => ({ ...x, sequence_number: i + 2 }));
    await assert.rejects(readResponseTerminal(events, { cursor, request }), ResponseStreamProtocolError);
    assert.deepEqual([cursor.sequence_number, cursor.terminal], [1, false]);
  }
  assert.equal(await readResponseTerminal([{ ...pair[0], sequence_number: 2 }],
    { cursor: new ResponseStreamCursor('r', 1), request, retrieveStored: () => saved }), saved);
});

test('managed agent paths and visible owners remain bound on interruption', () => {
  const { call, receipt, response, request } = managedFixture();
  request.multi_agent = { enabled: true };
  const name = 'multi_agent_resume_subagent';
  const first = { ...call, id: 'agentop_child_a', name };
  for (const [owner, valid] of [['root' + ('/' + 'x'.repeat(64)).repeat(4), true], ['root', false],
    ['reader', false], ['root//a', false], ['root/' + 'a'.repeat(65), false], ['root' + '/a'.repeat(513), false]]) {
    const output = JSON.stringify({ owner, result: {} });
    const result = { ...receipt, id: 'agentop_child_b', name, output };
    const value = { ...response, status: 'failed', output: [first, result] };
    if (valid) {
      assert.deepEqual(responseClientCalls(value, { request }), []);
      const denied = { ...request, multi_agent: { enabled: false } };
      assert.throws(() => readResponseResource(value, { request: denied }), ResponseStreamProtocolError);
    } else assert.throws(() => readResponseResource(value, { request }), ResponseStreamProtocolError);
  }
  const pair = delegatedFixture().pair('list_agents', {}, { agents: [] });
  for (const output of [[...pair, ...response.output], [...response.output, ...pair]]) {
    const value = { ...response, status: 'failed', output };
    assert.throws(() => responseClientCalls(value, {request}), /budget/);
    const two = {...request, max_tool_calls: 2};
    assert.deepEqual(responseClientCalls(value, {request: two}), []);
    value.output = output.map(x => ({ ...x, call_id: 'c' }));
    assert.throws(() => readResponseResource(value, {request: two}), ResponseStreamProtocolError);
  }
});

test('other events cannot split one managed checkpoint', async () => {
  const { call, response, request } = managedFixture();
  const events = [
    { type: 'response.output_item.added', sequence_number: 2, output_index: 0, item: call },
    { type: 'response.keep_alive', sequence_number: 3 },
    { type: 'response.output_item.done', sequence_number: 4, output_index: 0, item: call },
  ];
  const cursor = new ResponseStreamCursor('r', 1);
  await assert.rejects(readResponseTerminal(events, { cursor, request,
    retrieveStored: () => ({ ...response, status: 'failed' }) }), /Reordered managed/);
  assert.deepEqual([cursor.sequence_number, cursor.terminal], [1, false]);
});

test('a cut between whole managed checkpoints can include unrelated events', async () => {
  const { response, request } = managedFixture();
  const tail = response.output.map(x => ({ ...x, id: x.id + 'b', call_id: 'b' }));
  const saved = { ...response, status: 'failed', output: [...response.output, ...tail] };
  const frames = saved.output.flatMap((item, index) => ['added', 'done'].map(edge =>
    ({ type: 'response.output_item.' + edge, output_index: index, item })));
  frames.splice(4, 0, { type: 'response.keep_alive' });
  frames.push({ type: 'response.failed', response: saved });
  const events = frames.map((x, i) => ({ ...x, sequence_number: i + 2 }));
  for (const [after, part] of [[1, events.slice(0, 5)], [5, events.slice(4)]]) {
    const cursor = new ResponseStreamCursor('r', after);
    await assert.rejects(readResponseTerminal(part, {cursor, request, retrieveStored: () => saved}), /budget/);
    assert.equal(cursor.terminal, false);
    const fresh = new ResponseStreamCursor('r', after);
    assert.equal(await readResponseTerminal(part, {cursor: fresh, request: {...request, max_tool_calls: 2},
      retrieveStored: () => saved}), saved);
    assert.equal(fresh.terminal, after === 5);
  }
});

test('a resumed managed result must match before advancing the cursor', async () => {
  const { receipt, response, request } = managedFixture();
  const events = [
    { type: 'response.output_item.done', sequence_number: 5, output_index: 1, item: { ...receipt, output: '{}' } },
    { type: 'response.completed', sequence_number: 6, response },
  ];
  const cursor = new ResponseStreamCursor('r', 4);
  const saved = {...response, status: 'cancelled'};
  const opts = {cursor, request, retrieveStored: () => saved};
  await assert.rejects(readResponseTerminal(events.slice(0, 1), opts), ResponseStreamProtocolError);
  for (const status of ['failed', 'incomplete']) {
    const last = { ...events[1], type: 'response.' + status, response: { ...response, status } };
    await assert.rejects(readResponseTerminal([events[0], last], { cursor, request }), ResponseStreamProtocolError);
    assert.deepEqual([cursor.sequence_number, cursor.terminal], [4, false]);
  }
  await assert.rejects(readResponseTerminal(events, { cursor, request }), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 4);
  events[0].item = receipt;
  assert.equal(await readResponseTerminal(events.slice(0, 1), opts), saved);
  assert.equal(await readResponseTerminal(events, { cursor, request }), response);
  assert.equal(cursor.sequence_number, 6);
});

function promptFrames() {
  const url = new URL('../../docs/evidence/serve-prompts-business-20261110/background-replay.wire', import.meta.url);
  return readFileSync(url, 'utf8').split(/\r?\n/).filter(line => line.startsWith('data:'))
    .map(line => JSON.parse(line.slice(5)));
}

test('bind original text fields before tool dispatch or stream commit', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const fields = {user:'', safety_identifier:'𐀀'.repeat(128), personality:'pragmatic'};
  const {prompt,model,tools,tool_choice,parallel_tool_calls,background} = reply;
  const request = {prompt,model,tools,tool_choice,parallel_tool_calls,background,stream:true,...fields};
  for (const event of frames) if (event.response) Object.assign(event.response,fields);
  assert.deepEqual(responseClientCalls(reply,{request}),reply.output);
  assert.equal(await readResponseTerminal(frames,{request}),reply);
  for (const key of Object.keys(fields)) {
    const mismatch = error => error instanceof ResponseStreamProtocolError &&
      error.message.includes(key) && !error.message.includes('private-conflict');
    const omitted = {...request};
    delete omitted[key];
    assert.throws(() => responseClientCalls(reply,{request:omitted}),mismatch);
    for (const value of [null,'private-conflict','friendly',1]) {
      assert.throws(() => responseClientCalls({...reply,[key]:value},{request}),mismatch);
    }
    for (const [index,position] of [[0,null],[1,0],[2,1],[-1,2]]) {
      const changed = structuredClone(frames), cursor = new ResponseStreamCursor();
      delete changed.at(index).response[key];
      await assert.rejects(readResponseTerminal(changed,{request,cursor}),mismatch);
      assert.equal(cursor.sequence_number,position);
      assert.equal(cursor.terminal,false);
      if (index === 0) assert.equal(cursor.response_id,null);
    }
  }
});

test('preserve omitted identifiers, projections and accepted old work', () => {
  const reply = promptFrames().at(-1).response, body = {prompt:reply.prompt};
  for (const key of ['user','safety_identifier']) {
    const empty = {request:{...body,[key]:null}};
    assert.equal(readResponseResource(reply,empty),reply);
    for (const value of ['', '𐀀'.repeat(4096)]) {
      const old = {...reply,[key]:value};
      assert.equal(readResponseResource(old,{request:{...body,[key]:value}}),old);
      assert.equal(readResponseResource(old,{request:body}),old);
      assert.throws(() => responseClientCalls(old,empty),ResponseStreamProtocolError);
    }
    for (const invalid of ['𐀀'.repeat(4097),'\ud800',1,false]) {
      assert.throws(() => responseClientCalls(reply,{request:{...body,[key]:invalid}}),
        ResponseStreamProtocolError);
    }
  }
  for (const personality of [null,'','other',true]) {
    assert.throws(() => readResponseResource(reply,{request:{...body,personality}}),/personality/);
  }
  delete reply.created_at;
  for (const [key,value] of [['user','x'],['safety_identifier','x'],['personality','friendly']]) {
    const request = {...body,[key]:value};
    assert.throws(() => readResponseResource(reply,{request}),/Missing original Response field/);
    const matching = {...reply,[key]:value};
    assert.equal(readResponseResource(matching,{request}),matching);
    assert.throws(() => responseClientCalls({...reply,[key]:'other'},{request}),ResponseStreamProtocolError);
  }
});

test('reject text conflict before binding a terminal only notification', async () => {
  const cursor = new ResponseStreamCursor();
  const event = {type:'response.completed',sequence_number:0,
    response:{id:'resp_bad',status:'completed',user:'other'}};
  await assert.rejects(readResponseTerminal([event],{request:{user:'local'},cursor}),/user/);
  assert.deepEqual([cursor.response_id,cursor.sequence_number,cursor.terminal],[null,null,false]);
});

test('replay requires prompt call events and the same progress identity', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const body = { prompt: { id: reply.prompt.id }, stream: true, store: true, background: true };
  for (const event of frames) if (event.response) event.response.tool_choice = 'auto';
  let cursor = new ResponseStreamCursor(reply.id);
  await assert.rejects(readResponseTerminal(frames.slice(0, 3), { request: body, cursor }), /before a terminal/);
  const replay = (events, observed) => replayStoredResponse(
    { responses: { retrieve: async () => events } }, body, { cursor, observed });
  assert.equal(await replay(frames), reply);
  const skipped = [frames[0], ...frames.slice(2)].map((event, i) => ({ ...event, sequence_number: i }));
  await assert.rejects(replay(skipped), /saved progress/);
  await assert.rejects(replay([...frames.slice(0,3), { ...frames.at(-1), sequence_number: 3 }]), /Missing tool event/);
  for (const patch of [{ created_at: 0 }, { model: 'other' }, { previous_response_id: 'resp_other' },
    { conversation: { id: 'conv_other' } }]) {
    const changed = structuredClone(frames);
    for (const event of changed) if (event.response) Object.assign(event.response, patch);
    await assert.rejects(replay(changed, reply), /response identity/);
    await assert.rejects(replay([changed[0], ...frames.slice(1)]), /response identity/);
  }
  assert.deepEqual([cursor.sequence_number, cursor.terminal], [2, false]);
  cursor = new ResponseStreamCursor(reply.id, 29);
  const observed = await readResponseTerminal(frames.slice(-1), { request: body, cursor });
  const fake = Array.from({length: 27}, (_, i) => ({ type: 'response.aux', sequence_number: i + 3 }));
  await assert.rejects(replay([...frames.slice(0,3), ...fake, frames.at(-1)], observed), /Missing tool event/);
  assert.equal(await replay(frames, observed), reply);
  assert.deepEqual([cursor.sequence_number, cursor.terminal], [30, true]);
});

test('check MCP declaration before local dispatch or accepting progress', async () => {
  const remote = { type: 'mcp', server_label: 'docs', server_description: 'Project',
    connector_id: 'connector_googledrive', allowed_tools: { read_only: true },
    require_approval: { always: { tool_names: ['read'] } } };
  const frames = promptFrames();
  for (const event of frames) event.response?.tools?.push(structuredClone(remote));
  const final = frames.at(-1).response;
  const [local] = final.tools;
  const submitted = { ...remote, authorization: 'marker', headers: { 'x-test': 'marker' } };
  const request = { prompt: final.prompt, tools: [local, submitted] };
  assert.equal(responseClientCalls(final, { request }).length, 1);
  for (const change of [{ server_label: 'other' }, { server_description: 'changed' },
    { allowed_tools: { read_only: false } }, { allowed_callers: ['programmatic'] },
    { require_approval: { never: { tool_names: ['read'] } } },
    { defer_loading: true }, { connector_id: 'connector_dropbox' }, { tunnel_id: 'marker' },
    { headers: {} }, { authorization: 'marker' }, { async: false }]) {
    assert.throws(() => responseClientCalls({ ...final, tools: [local, { ...remote, ...change }] }, { request }),
      error => error instanceof ResponseStreamProtocolError && !error.message.includes('marker'));
  }
  const { connector_id, ...missing } = remote;
  for (const tools of [[local], [remote, local], [local, remote, remote], [local, missing]]) {
    assert.throws(() => readResponseResource({ ...final, tools }, { request }), ResponseStreamProtocolError);
  }
  frames[1].response.tools.at(-1).require_approval = 'never';
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames, { request, cursor }), /client tool declaration/);
  assert.equal(cursor.sequence_number, 0);
  assert.equal(cursor.terminal, false);
});

test('verify the function echo before accepting progress or handing out calls', async () => {
  const frames = promptFrames();
  const final = frames.at(-1).response;
  const [tool] = final.tools;
  const request = { prompt: final.prompt, tools: structuredClone(final.tools) };
  for (const change of [{ name: 'other' }, { strict: false }, { description: 'changed' },
    { parameters: {} }, { output_schema: { type: 'object' } }, { allowed_callers: ['programmatic'] },
    { defer_loading: true }, { async: true }]) {
    const bad = { ...final, tools: [{ ...tool, ...change }] };
    assert.throws(() => responseClientCalls(bad, { request }), ResponseStreamProtocolError);
  }
  for (const tools of [null, [], [tool, tool], [{ type: 'namespace', name: 'n', tools: [tool] }]]) {
    assert.throws(() => readResponseResource({ ...final, tools }, { request }), ResponseStreamProtocolError);
  }
  const missing = { ...final };
  delete missing.tools;
  assert.throws(() => readResponseResource(missing, { request }), ResponseStreamProtocolError);
  frames[1].response.tools[0].name = 'changed';
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames, { request, cursor }), /client tool declaration/);
  assert.equal(cursor.sequence_number, 0);
  assert.equal(cursor.terminal, false);
});

test('locally derived defaults can confirm a function without installing an echoed schema', () => {
  const final = promptFrames().at(-1).response;
  const [tool] = structuredClone(final.tools);
  delete tool.strict;
  delete tool.parameters.required;
  delete tool.parameters.additionalProperties;
  const original = structuredClone(tool);
  for (const value of [tool, { ...tool, strict: null }]) {
    const request = { prompt: final.prompt, tools: [value] };
    assert.deepEqual(responseClientCalls(final, { request }), final.output);
    const bad = structuredClone(final);
    bad.tools[0].parameters.required = ['path'];
    assert.throws(() => responseClientCalls(bad, { request }), ResponseStreamProtocolError);
  }
  assert.deepEqual(tool, original);
});

test('reloading a request can reorder properties only for implicitly generated required arrays', async () => {
  const frames = promptFrames();
  const final = frames.at(-1).response;
  const request = { prompt: final.prompt, tools: structuredClone(final.tools) };
  const tool = request.tools[0];
  delete tool.strict;
  delete tool.parameters.required;
  delete tool.parameters.additionalProperties;
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0, 2), { request, cursor }), ResponseStreamProtocolError);
  assert.equal(cursor.sequence_number, 1);
  const stored = JSON.parse(JSON.stringify(request));
  const schema = stored.tools[0].parameters;
  schema.properties = Object.fromEntries(Object.entries(schema.properties).reverse());
  assert.equal(await readResponseTerminal(frames.slice(2), { request: stored, cursor }), final);
  for (const flag of ['async', 'defer_loading']) {
    const bad = structuredClone(final);
    bad.tools[0][flag] = null;
    assert.throws(() => responseClientCalls(bad, { request: stored }), ResponseStreamProtocolError);
  }
  const explicit = { ...request, tools: structuredClone(final.tools) };
  explicit.tools[0].parameters.required.reverse();
  assert.throws(() => responseClientCalls(final, { request: explicit }), ResponseStreamProtocolError);
  const empty = { type: 'function', name: 'empty', strict: false };
  explicit.tools = [...final.tools, empty];
  for (const missing of [empty, { ...empty, parameters: null }]) {
    const reply = { ...final, tools: [...final.tools, missing] };
    assert.throws(() => responseClientCalls(reply, { request: explicit }), /client tool declaration/);
  }
});

test('implicit initial declaration stays bound after replacement', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const original = structuredClone(reply.tools[0]);
  delete original.strict;
  let request = { prompt: reply.prompt, tools: [original] };
  assert.deepEqual(responseClientCalls(reply, { request }), reply.output);
  for (const frame of frames) if (frame.response) frame.response.tools[0].strict = false;
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames, { request, cursor }), /client tool declaration/);
  assert.deepEqual([cursor.sequence_number, cursor.terminal], [null, false]);

  reply.tools[0].strict = true;
  Object.assign(reply, { previous_response_id: 'resp_prior', prompt: null });
  const prior = { ...original, parameters: { type: 'object', properties: { n: { type: 'integer' } } },
    output_schema: { type: 'integer' } };
  const toolHistory = { inherited: { previous_response_id: 'resp_prior',
    items: [{ type: 'additional_tools', role: 'developer', tools: [prior] }] } };
  request = { previous_response_id: 'resp_prior', input: 'read', tools: [original] };
  const [call] = reply.output;
  call.arguments = '{"n":7}';
  const options = { request, toolHistory, responseId: reply.id };
  const fill = value => responseToolOutputs(reply, new Map([[call.call_id, value]]), options);
  assert.equal(fill('794')[0].output, '794');
  assert.throws(() => fill('"other"'), /result differs/);
  reply.tools[0].strict = false;
  assert.throws(() => fill('794'), /client tool declaration/);
});

test('nested implicit defaults retain literal arrays and mixed custom tool declarations', () => {
  const final = promptFrames().at(-1).response;
  const nested = { type: 'object', properties: { z: { type: 'string' }, a: { type: 'number' } },
    default: { required: ['z', 'a'] } };
  const schema = { type: 'object', properties: { rows: { type: 'array', items: nested } } };
  const custom = { type: 'custom', name: 'raw', format: { type: 'grammar', syntax: 'regex', definition: 'read' } };
  final.tools.push(custom, { type: 'function', name: 'other', parameters: schema });
  const request = { prompt: final.prompt, tools: structuredClone(final.tools) };
  const stored = request.tools[2].parameters.properties.rows.items;
  stored.properties = Object.fromEntries(Object.entries(stored.properties).reverse());
  final.tools[2].strict = true;
  Object.assign(schema, { required: ['rows'], additionalProperties: false });
  Object.assign(nested, { required: ['z', 'a'], additionalProperties: false });
  assert.deepEqual(responseClientCalls(final, { request }), final.output);
  for (const invalid of [['a'], ['a', 'a'], ['a', 'z', 'other']]) {
    nested.required = invalid;
    assert.throws(() => responseClientCalls(final, { request }), ResponseStreamProtocolError);
  }
  nested.required = ['z', 'a'];
  nested.default.required.reverse();
  assert.throws(() => responseClientCalls(final, { request }), ResponseStreamProtocolError);
  nested.default.required.reverse();
  custom.format.definition = 'write';
  assert.throws(() => responseClientCalls(final, { request }), ResponseStreamProtocolError);
  custom.format.definition = 'read';
  final.tools.reverse();
  assert.throws(() => responseClientCalls(final, { request }), ResponseStreamProtocolError);
});

test('prompts keep explicit tool bindings and subsequent replacements', async () => {
  const frames = promptFrames();
  const final = frames.at(-1).response;
  const tool = structuredClone(final.tools[0]);
  tool.strict = true;
  const request = { prompt: final.prompt, tools: [tool] };
  assert.deepEqual(responseClientCalls(final, { request }), final.output);
  tool.parameters.properties.path = { type: 'string', format: 'hostname' };
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames, { request, cursor }), /client tool declaration/);
  assert.equal(cursor.sequence_number, null);
  const replacement = structuredClone(final.tools);
  for (const frame of frames) {
    if (frame.response) frame.response.tools = structuredClone(request.tools);
  }
  await assert.rejects(readResponseTerminal(frames, { request, cursor }), /differ from declaration/);
  assert.equal(cursor.sequence_number, 2);
  assert.throws(() => responseClientCalls(final, { request }), ResponseStreamProtocolError);
  request.input = [{ type: 'additional_tools', tools: replacement }];
  assert.deepEqual(responseClientCalls(final, { request }), final.output);
  delete request.input;
  Object.assign(tool, { strict: false, allowed_callers: ['programmatic'] });
  final.tools = structuredClone(request.tools);
  assert.throws(() => responseClientCalls(final, { request }), ResponseStreamProtocolError);
});

test('check inference settings before handing out a tool', () => {
  const resource = promptFrames().at(-1).response;
  const request = {prompt: resource.prompt, truncation: 'disabled',
    reasoning: {effort: 'none', mode: 'standard', context: 'auto'}};
  assert.deepEqual(responseClientCalls(resource, {request}), resource.output);
  for (const change of [{effort: null}, {mode: 'pro'}, {context: 'auto'}]) {
    const bad = {...resource, reasoning: {...resource.reasoning, ...change}};
    assert.throws(() => responseClientCalls(bad, {request}), ResponseStreamProtocolError);
  }
  assert.throws(() => responseClientCalls({...resource, truncation: 'auto'}, {request}), ResponseStreamProtocolError);
});

test('validate supplied operation settings before handing out a tool', () => {
  const resource = promptFrames().at(-1).response;
  const request = { prompt: resource.prompt, background: null, store: null, metadata: null };
  resource.background = false;
  assert.deepEqual(responseClientCalls(resource, {request}), resource.output);
  for (const [key, value] of [['background', true], ['store', false], ['store', 1],
    ['metadata', null], ['metadata', {job:'elsewhere'}]]) {
    const bad = {...resource, [key]: value};
    assert.throws(() => responseClientCalls(bad, {request}), ResponseStreamProtocolError);
    delete bad[key];
    assert.throws(() => responseClientCalls(bad, {request}), ResponseStreamProtocolError);
    delete bad.created_at;
    assert.deepEqual(responseClientCalls(bad, {request}), resource.output);
  }
  for (const patch of [{store:1}, {background:0}, {metadata:[]}, {metadata:{job:1}},
    {metadata:{['a'.repeat(65)]:''}}, {metadata:{'':'a'.repeat(513)}},
    {metadata:Object.fromEntries(Array.from({length:17}, (_, i) => [String(i), '']))}]) {
    assert.throws(() => responseClientCalls({...resource, ...patch}, {request:{...request, ...patch}}),
      ResponseStreamProtocolError);
  }
  const metadata = { job: 'one', ['调'.repeat(64)]: '😀'.repeat(512) };
  resource.metadata = Object.fromEntries(Object.entries(metadata).reverse());
  assert.deepEqual(responseClientCalls(resource, {request:{...request, metadata}}), resource.output);
  assert.deepEqual(responseClientCalls(resource, {request:{prompt:resource.prompt}}), resource.output);
});

test('a conflicting terminal-only response cannot bind the first cursor ID', async () => {
  const request = { metadata:{job:'one'}, store:true, background:false };
  const frame = { type:'response.completed', sequence_number:0,
    response:{ ...request, id:'resp_right', status:'completed' } };
  const cursor = new ResponseStreamCursor();
  for (const change of [{metadata:{}}, {store:false}, {background:true}]) {
    async function* source() {
      yield { ...frame, response:{...frame.response, id:'resp_wrong', ...change} };
      assert.fail('advanced beyond a conflicting terminal');
    }
    await assert.rejects(readResponseTerminal(source(), {request, cursor}), ResponseStreamProtocolError);
    assert.deepEqual([cursor.response_id, cursor.sequence_number, cursor.terminal], [null, null, false]);
  }
  assert.equal(await readResponseTerminal([frame], {request, cursor}), frame.response);
  assert.deepEqual([cursor.response_id, cursor.sequence_number, cursor.terminal], ['resp_right', 0, true]);
});

test('bind the target serialized by Node when unused MCP selectors are undefined', () => {
  const tool = { type: 'mcp', server_label: 'docs', server_url: 'https://q4t.invalid/mcp',
    connector_id: undefined, tunnel_id: undefined };
  const request = { tools: [tool] };
  const response = { ...JSON.parse(JSON.stringify(request)), object: 'response', id: 'r',
    status: 'completed', output: [] };
  assert.equal(readResponseResource(response, { request }), response);
  for (const connector_id of [null, 'connector_googledrive']) {
    const bad = { tools: [{ ...tool, connector_id }] };
    assert.throws(() => readResponseResource(response, { request: bad }), /MCP target/);
    assert.throws(() => readResponseResource({ ...response, ...bad }, { request }), /MCP target/);
  }
  assert.throws(() => readResponseResource({ ...response, tools: [tool] }, { request }), /MCP target/);
});

test('terminal MCP policy precedes cursor binding even on disconnect', async () => {
  const tool = { type: 'mcp', server_label: 'docs', tunnel_id: 'one' };
  const request = { tools: [tool] }, cursor = new ResponseStreamCursor();
  const frame = { type: 'response.completed', sequence_number: 0,
    response: { id: 'resp_right', object: 'response', status: 'completed', output: [], tools: [tool] } };
  for (const patch of [{ require_approval: 'never' }, { tunnel_id: 'other' }]) {
    async function* conflict() {
      yield { ...frame, response: { ...frame.response, id: 'resp_wrong', tools: [{ ...tool, ...patch }] } };
      assert.fail('advanced past a conflicting MCP declaration');
    }
    await assert.rejects(readResponseTerminal(conflict(), { request, cursor }), /client tool declaration/);
    assert.deepEqual([cursor.response_id, cursor.sequence_number, cursor.terminal], [null, null, false]);
  }
  async function* interrupted() {
    yield frame;
    throw new Error('offline');
  }
  await assert.rejects(readResponseTerminal(interrupted(), { request, cursor }), /offline/);
  assert.deepEqual([cursor.response_id, cursor.sequence_number, cursor.terminal], ['resp_right', null, false]);
  assert.equal(await readResponseTerminal([frame], { request, cursor }), frame.response);
  assert.equal(cursor.terminal, true);
});

test('freeze operation metadata before consuming progress', async () => {
  const frames = promptFrames(), cursor = new ResponseStreamCursor();
  const request = { prompt: frames[0].response.prompt, metadata: {job:'one'} };
  async function* source() {
    request.metadata.job = 'two';
    frames[0].response.metadata = {job:'one'};
    yield frames[0];
    frames[1].response.metadata = {job:'two'};
    yield frames[1];
    assert.fail('advanced beyond a different operation');
  }
  await assert.rejects(readResponseTerminal(source(), {request, cursor}), /metadata/);
  assert.equal(cursor.sequence_number, 0);
  assert.equal(cursor.terminal, false);
});

test('check explicit generation settings on direct tools', () => {
  const resource = promptFrames().at(-1).response;
  const settings = {max_output_tokens: 32, temperature: 0, top_p: 1, instructions: '查表'};
  Object.assign(resource, settings);
  const request = {prompt: resource.prompt, ...settings};
  assert.deepEqual(responseClientCalls(resource, {request}), resource.output);
  for (const [key, value] of Object.entries({temperature: false, top_p: 0.5, instructions: null, max_output_tokens: 31})) {
    const bad = {...resource, [key]: value};
    assert.throws(() => responseClientCalls(bad, {request}), ResponseStreamProtocolError);
    delete bad[key];
    assert.throws(() => responseClientCalls(bad, {request}), ResponseStreamProtocolError);
    responseClientCalls(resource, {request: {...request, [key]: null}});
  }
  for (const patch of [{temperature: true}, {temperature: NaN}, {top_p: -1}, {max_output_tokens: 1.5},
    {max_output_tokens: 2**31}, {instructions: 1}]) {
    assert.throws(() => responseClientCalls({...resource, ...patch},
      {request: {...request, ...patch}}), ResponseStreamProtocolError);
  }
});

test('native prompt overrides and effective generation defaults', () => {
  const saved = promptFrames().at(-1).response;
  const body = {model:saved.model, prompt:saved.prompt, background:true};
  const changed = {...saved, top_p:0.5, truncation:'auto', text:{format:{type:'text'},verbosity:'low'},
    reasoning:{...saved.reasoning, mode:'pro', context:'current_turn'}};
  for (const service_tier of [null,'auto','default','scale','fast','priority','ultrafast','flex']) {
    assert.deepEqual(responseClientCalls(changed, {request:{...body,service_tier}}), changed.output);
  }
  for (const override of [{temperature:null}, {top_p:null}, {truncation:null}, {text:{}},
      {text:{verbosity:null}}, {reasoning:null}, {reasoning:{effort:'none'}}]) {
    assert.throws(() => responseClientCalls(changed, {request:{...body,...override}}), /native default/);
  }
  const request = {...body, top_p:.5, truncation:'auto',
    reasoning:{effort:'none',mode:'pro',context:'current_turn'}, text:{verbosity:'low'}};
  assert.deepEqual(responseClientCalls(changed,{request}), changed.output);
  for (const key of ['service_tier','text','reasoning']) {
    const partial = {...saved};
    delete partial[key];
    assert.throws(() => responseClientCalls(partial, {
      request:{...body,text:{},reasoning:{effort:'none'}}}), ResponseStreamProtocolError);
  }
});

test('generation default errors precede progress and lookup', async () => {
  const frames = promptFrames(), first = frames[0].response;
  const request = {model:first.model, prompt:first.prompt, background:true, stream:true, top_p:null};
  frames[1].response.top_p = true;
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames,{cursor,request}), /top_p/);
  assert.equal(cursor.sequence_number,0);
  const sdk = {responses:{retrieve:() => assert.fail('unexpected lookup')}};
  for (const patch of [{service_tier:'other'},{text:null},{text:{format:null}},{reasoning:{mode:null}}]) {
    await assert.rejects(retrieveStoredResponse(sdk,{...request,...patch},{responseId:first.id}),
      ResponseStreamProtocolError);
  }
});

test('native defaults reject first terminal before binding ID', async () => {
  const last = promptFrames().at(-1), saved = last.response;
  saved.top_p = .5;
  const request = {model:saved.model, prompt:saved.prompt, background:true, stream:true, top_p:null};
  const cursor = new ResponseStreamCursor();
  async function* cut() {
    yield {...last,sequence_number:0};
    assert.fail('advanced past the invalid terminal');
  }
  await assert.rejects(readResponseTerminal(cut(), {cursor, request}), /top_p/);
  assert.deepEqual([cursor.response_id, cursor.sequence_number, cursor.terminal],[null,null,false]);
});

function replayGeneration() {
  // Preserve the generation options of prompt_acceptance.definitions()['tool'].
  return {temperature:0,reasoning:{effort:'none'},max_output_tokens:192};
}

test('registered search split targets', async () => {
  const reply = promptFrames().at(-1).response;
  const saved = {...reply,tool_choice:'auto',tools:[]};
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const call = {type:'tool_search_call',id:'find',execution:'client',status:'completed',
    call_id:'query',arguments:{query:'project'}};
  const found = {type:'tool_search_output',call_id:'query',tools:reply.tools};
  const result = {...found,id:'answer',execution:'client',status:'completed'};
  const ref = {type:'item_reference',id:'find'}, outputRef = {id:'answer'};
  const server = {...call,execution:'server',call_id:null};
  const settings = {...replayGeneration(),tools:[]};
  const promptVersion = {...saved.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const another = {...call,id:'second',call_id:'other'};
  for (const [prefix,tail,originals] of [
    [[ref],[found],[call]], [[ref],[{...found,status:null}],[call]], [[ref],[outputRef],[call,result]],
    [[ref],[{...found,execution:'server',call_id:null}],[server]],
    [[ref],[{type:'tool_search_output',execution:'server',tools:reply.tools}],[server]],
    [[ref,{id:'second'}],[{...found,call_id:'other',tools:[]},found],[call,another]],
    [[ref],[{...found,status:'in_progress',tools:[]},found],[call]],
  ]) {
    settings.input = prefix;
    request.input = tail;
    const params = {request,promptVersion,toolHistory:{referenced_items:originals}};
    const before = structuredClone(params);
    assert.deepEqual(responseClientCalls(saved,params),reply.output);
    assert.deepEqual(params,before);
  }
  let sent = 0;
  const client = {responses:{cancel:() => ++sent,retrieve:() => ++sent}};
  const collision = {type:'function_call',name:'old',call_id:'query',arguments:'{}'};
  const partial = {...result};
  delete partial.execution;
  for (const [prefix,tail,originals] of [
    [[call],[found],[]], [[ref,found],[],[call]], [[call],[outputRef],[result]],
    [[ref],[],[call]], [[ref],[found],[]], [[ref],[found,found],[call]],
    [[ref],[found],[{...call,status:'incomplete'}]],
    [[ref],[found],[server]], [[ref],[{...found,execution:null}],[call]],
    [[ref],[{...found,status:'in_progress'}],[call]], [[ref],[{...found,call_id:'other'}],[call]],
    [[ref],[{...found,id:'find'}],[call]], [[ref],[found,collision],[call]],
    [[ref],[{role:'developer',content:'more'},found],[call]], [[ref],[outputRef],[call,partial]],
    [[],[call,{...found,status:'done'}],[]],
  ]) {
    settings.input = prefix;
    request.input = tail;
    for (const lookup of [retrieveStoredResponse,cancelBackgroundResponse])
      await assert.rejects(lookup(client,request,{responseId:reply.id,promptVersion,
        toolHistory:{referenced_items:originals},beta:true}),ResponseStreamProtocolError);
  }
  assert.equal(sent,0);
  settings.input = [ref];
  for (const input of [[{...found,status:'incomplete'}],[{...found,status:'in_progress'},{...found,tools:[]}]])
    assert.throws(() => responseClientCalls(saved,{request:{...request,input},promptVersion,
      toolHistory:{referenced_items:[call]}}),ResponseStreamProtocolError);
});

test('registered search inherited activation order', () => {
  const reply = promptFrames().at(-1).response;
  const saved = {...reply,tool_choice:'auto',tools:[],previous_response_id:'resp_old'};
  const request = {prompt:{id:reply.prompt.id},previous_response_id:'resp_old',input:[],background:true,stream:true};
  const call = {type:'tool_search_call',id:'find',execution:'client',status:'completed',
    call_id:'query',arguments:{query:'project'}};
  const found = {type:'tool_search_output',id:'result',execution:'client',status:'completed',
    call_id:'query',tools:reply.tools};
  const toolHistory = {inherited:{previous_response_id:'resp_old',items:[call]},referenced_items:[found]};
  const settings = {...replayGeneration(),tools:[],input:[{id:'result'}]};
  const promptVersion = {...saved.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const params = {request,promptVersion,toolHistory};
  assert.deepEqual(responseClientCalls(saved,params),reply.output);
  const replacement = {type:'additional_tools',role:'developer',tools:[{type:'custom',name:reply.tools[0].name}]};
  request.input = [replacement];
  assert.throws(() => responseClientCalls(saved,params),ResponseStreamProtocolError);
  request.input = [replacement,{...replacement,tools:reply.tools}];
  assert.deepEqual(responseClientCalls(saved,params),reply.output);
  request.input = [];
  for (const prior of [[],[{...call,call_id:'other'}],[{...call,execution:null}],[call,call]]) {
    toolHistory.inherited.items = prior;
    assert.throws(() => responseClientCalls(saved,params),ResponseStreamProtocolError);
  }
});

test('registered web search live overrides before lookup', async () => {
  const reply = promptFrames().at(-1).response;
  const web = {type:'web_search',filters:{allowed_domains:['docs.project.invalid']}};
  const settings = {...replayGeneration(),tools:reply.tools,input:[{role:'user',content:'query'}]};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  let sent = 0;
  const sdk = {responses:{retrieve:() => ++sent}};
  for (const patch of [{tools:[{...web,filters:{allowed_domains:['bad/path']}}]},
    {tools:[{type:'file_search',vector_store_ids:['vs_a','vs_a']}]},
    {tools:reply.tools,tool_choice:{type:'web_search'}},
    {tool_choice:{type:'web_search_preview'}},{tool_choice:{type:'web_search',name:'docs'}}]) {
    await assert.rejects(retrieveStoredResponse(sdk,{...request,...patch},{responseId:reply.id,promptVersion}),
      ResponseStreamProtocolError);
  }
  assert.equal(sent,0);
});

test('registered web search mixed number bytes', () => {
  const reply = promptFrames().at(-1).response;
  const saved = {...reply,tool_choice:'auto'};
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true,tools:reply.tools,tool_choice:'auto'};
  const settings = {...replayGeneration(),tools:[{type:'web_search'}]};
  const definition = {variables:{},request:settings};
  const promptVersion = {...saved.prompt,object:'prompt.version',definition};
  const read = toolHistory => responseClientCalls(saved,{request,promptVersion,toolHistory});
  const base = {type:'file_search',vector_store_ids:['vs_docs']};
  // Each member of an in-list, and the list itself, cost 64 plus the key.
  const values = [0.75,'x'.repeat(65536 - 3 * 65 - 4)];
  const mixed = {...base,filters:{type:'in',key:'x',value:values}};
  settings.tools.push(mixed);
  assert.deepEqual(read(),reply.output);
  values[1] += 'a';
  assert.throws(() => read(),ResponseStreamProtocolError);
  settings.tools.pop();
  settings.input = [{id:'extra'}];
  const row = {type:'additional_tools',id:'extra',role:'developer',tools:[mixed]};
  const history = {referenced_items:[row]};
  for (const number of [0.75,JSON.rawJSON('0.75'),JSON.rawJSON('0.75000000000000001')]) {
    values[0] = number;
    values[1] = 'x'.repeat(65536 - 3 * 65 - JSON.stringify(number).length);
    assert.deepEqual(read(history),reply.output);
    values[1] += 'a';
    assert.throws(() => read(history),ResponseStreamProtocolError);
  }
  settings.tools.push({...base,ranking_options:{score_threshold:0.75}});
  settings.input = '';
  settings.input = 'x'.repeat(256 * 1024 - Buffer.byteLength(JSON.stringify(definition)));
  assert.deepEqual(read(),reply.output);
  settings.input += 'a';
  assert.throws(() => read(),ResponseStreamProtocolError);
});

test('registered web search complete history', () => {
  const base = {type:'web_search'};
  const call = {id:'ws',type:'web_search_call',status:'completed',action:{type:'search',query:'x',queries:['x']}};
  for (const selector of [{conversation:'conv_docs'},{previous_response_id:'previous'}]) {
    const prompt = {id:'p',version:'1'};
    const request = {...selector,input:'lookup',prompt,tools:[],tool_choice:'auto'};
    const reply = {...selector,id:'r',object:'response',status:'completed',prompt,tools:[],tool_choice:'auto',output:[call]};
    if (selector.conversation) reply.conversation = {id:'conv_docs'};
    const promptVersion = {...prompt,object:'prompt.version',definition:{variables:{},request:{tools:[base]}}};
    const opts = {request,promptVersion};
    assert.equal(readResponseResource(reply,opts),reply);
    const items = [];
    opts.toolHistory = {inherited:{...selector,items}};
    assert.throws(() => readResponseResource(reply,opts),/Undeclared web search/);
    items.push({type:'additional_tools',id:'prior',role:'developer',tools:[base]});
    assert.equal(readResponseResource(reply,opts),reply);
  }
});

test('registered web search selection boundaries', () => {
  const reply = promptFrames().at(-1).response;
  const saved = {...reply,tool_choice:'auto'};
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true,tools:reply.tools,tool_choice:'auto'};
  const web = {type:'web_search'}, alias = {type:'web_search_2025_08_26'};
  const preview = {type:'web_search_preview'}, file = {type:'file_search'};
  const docs = {...file,vector_store_ids:['vs_docs']};
  const choice = {type:'allowed_tools',mode:'auto',tools:[alias,file]};
  const settings = {...replayGeneration(),tools:[...Array(63).fill(web),alias,...Array(64).fill(docs)],tool_choice:choice};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const read = () => responseClientCalls(saved,{request,promptVersion});
  assert.deepEqual(read(),reply.output);
  settings.tools[127] = preview;
  choice.tools.push(preview);
  assert.deepEqual(read(),reply.output);
  choice.tools.push(web);
  assert.throws(read,ResponseStreamProtocolError);
  Object.assign(settings,{tools:[web],tool_choice:alias});
  assert.deepEqual(read(),reply.output);
  for (const tool of [preview,{...web,filters:{allowed_domains:['bad/path']}},
    {...web,user_location:{country:'cn'}},{...web,image_settings:{max_results:1}},
    {...web,return_token_budget:'none'},{...web,search_content_types:['text','text']},
    {type:'namespace',name:'books',description:'docs',tools:[web]}]) {
    settings.tools = [tool];
    assert.throws(read,ResponseStreamProtocolError);
  }
});

test('registered interpreter complete history', () => {
  const base = {type:'code_interpreter',container:'cntr_docs'};
  const call = {id:'ci',type:'code_interpreter_call',status:'completed',code:'print(1)',container_id:'cntr_docs',outputs:null};
  for (const selector of [{conversation:'conv_docs'},{previous_response_id:'previous'}]) {
    const prompt = {id:'p',version:'1'};
    const request = {...selector,input:'lookup',prompt,tools:[],tool_choice:'auto'};
    const reply = {...selector,id:'r',object:'response',status:'completed',prompt,tools:[],tool_choice:'auto',output:[call]};
    if (selector.conversation) reply.conversation = {id:'conv_docs'};
    const promptVersion = {...prompt,object:'prompt.version',definition:{variables:{},request:{tools:[base]}}};
    const opts = {request,promptVersion};
    assert.equal(readResponseResource(reply,opts),reply);
    const items = [];
    opts.toolHistory = {inherited:{...selector,items}};
    assert.throws(() => readResponseResource(reply,opts),ResponseStreamProtocolError);
    items.push({type:'additional_tools',id:'prior',role:'developer',tools:[base]});
    assert.equal(readResponseResource(reply,opts),reply);
  }
});

test('registered schema result binding', () => {
  const ref = {id:'p',version:'1'};
  const schema = {type:'object',properties:{id:false,name:true},additionalProperties:{type:'integer'}};
  const fn = {type:'function',name:'title',strict:false,parameters:{},output_schema:schema};
  const settings = {tools:[fn]};
  const promptVersion = {...ref,object:'prompt.version',definition:{variables:{},request:settings}};
  const args = {request:{input:'go',prompt:ref},responseId:'r',promptVersion};
  const call = {type:'function_call',id:'f',call_id:'one',name:'title',arguments:'{}'};
  const reply = {id:'r',object:'response',status:'completed',prompt:ref,tools:[fn],tool_choice:'auto',output:[call]};
  const before = structuredClone(promptVersion);
  const build = value => responseToolOutputs(reply,new Map([['one',value]]),args);
  const good = ' {"name":"docs","revision":42} ';
  assert.equal(build(good)[0].output,good);
  for (const bad of ['{"id":1}', '{"revision":"bad"}']) assert.throws(() => build(bad), /Tool result/);
  assert.deepEqual(promptVersion,before);
});

test('registered schema dialects', async () => {
  const ref = {id:'p',version:'1'}, settings = {};
  const promptVersion = {...ref,object:'prompt.version',definition:{variables:{},request:settings}};
  const request = {input:'go',prompt:ref,tools:[],tool_choice:'auto'};
  const reply = {id:'resp_docs',object:'response',status:'completed',prompt:ref,tools:[],tool_choice:'auto',output:[]};
  const read = () => readResponseResource(reply,{request,promptVersion});
  const fn = {type:'function',name:'title'};
  const number = {type:'number',minimum:-1};
  const open = {type:'object',additionalProperties:number};
  for (const schema of [{},open,{anyOf:[false,true]},{enum:[1,true,'1']},
      {$ref:'#/properties/a~1b',properties:{'a/b':false}},
      {$defs:{unused:{}},items:{$ref:'#'}},{type:'array'}]) {
    settings.tools = [{...fn,output_schema:schema}];
    assert.equal(read(),reply);
    settings.tools = [{...fn,strict:true,parameters:schema}];
    assert.throws(read,ResponseStreamProtocolError);
  }
  for (const schema of [{type:['integer','integer']},{multipleOf:0},{enum:[1,1.0]},
      {type:'array',minLength:1},{unknown:true},{required:['id','id']},
      {$ref:'#/additionalProperties',additionalProperties:true},
      {$defs:{unused:{type:'unknown'}}},{anyOf:[]}]) {
    settings.tools = [{...fn,output_schema:schema}];
    assert.throws(read,ResponseStreamProtocolError);
    await assert.rejects(retrieveStoredResponse(null,request,{responseId:reply.id,promptVersion}),
        ResponseStreamProtocolError);
  }
  settings.tools = [{...fn,strict:true,parameters:{type:'object',additionalProperties:false,
    properties:{n:number},required:['n']}}];
  assert.equal(read(),reply);
  // Collect precedes Definition, and bounds precede the array items check.
  const over = 2**31, limit = {type:'array',maxItems:over-1}, large = {type:'array',maxItems:over};
  const child = {type:'string',maxLength:over};
  for (const [schema,pass] of [
    [{type:'object',properties:{x:limit}},true],
    [{type:'object',properties:{x:large}},false],
    [{type:'object',properties:{x:child},$defs:{dead:{anyOf:[]}}},true],
    [{type:'object',properties:{x:{type:'array',extra:true,maxItems:over}}},true],
    [{type:'object',properties:{x:{...large,extra:true}}},false],
  ]) {
    for (const option of [{},{strict:null}]) {
      settings.tools = [{...fn,parameters:schema,...option}];
      if (pass) assert.equal(read(),reply);
      else assert.throws(read,/capacity/);
    }
  }

  // Root + child + 19,998 branches exactly fill the graph. Properties
  // and $defs precede a malformed anyOf, while items follows it.
  const full = {anyOf:Array.from({length:19998},()=>({}))}, tooMany = {anyOf:[...full.anyOf,{}]};
  const base = {type:'object',anyOf:[]};
  for (const [schema,pass] of [
    [{...base,properties:{x:full}},true],
    [{...base,properties:{x:tooMany}},false],
    [{...base,$defs:{x:tooMany}},false],
    [{...base,items:tooMany},true],
    [{...base,properties:{x:tooMany},items:{type:'object',additionalProperties:true}},true],
  ]) {
    settings.tools = [{...fn,parameters:schema}];
    if (pass) assert.equal(read(),reply);
    else assert.throws(read,/capacity/);
  }
});

test('registered schema discovery', () => {
  const ref = {id:'p',version:'1'}, settings = {};
  const promptVersion = {...ref,object:'prompt.version',definition:{variables:{},request:settings}};
  const request = {input:'go',prompt:ref,tools:[],tool_choice:'auto'};
  const reply = {id:'r',object:'response',status:'completed',prompt:ref,tools:[],tool_choice:'auto',output:[]};
  const read = () => readResponseResource(reply,{request,promptVersion});
  const fn = {type:'function',name:'title',parameters:{$ref:'#/missing'}};
  const fresh = {...fn,parameters:null,strict:null};
  for (const tool of [fn,{...fn,strict:false}]) {
    settings.tools = [tool];
    assert.equal(read(),reply);
    settings.input = [{type:'additional_tools',id:'a',role:'developer',tools:[fresh]}];
    assert.throws(read,ResponseStreamProtocolError);
    delete settings.input;
    settings.tools.push({type:'custom',name:'other',defer_loading:true});
    assert.throws(read,ResponseStreamProtocolError);
  }
  delete settings.tools;
  request.tools = reply.tools = [{...fn,parameters:{type:'object',properties:[]}}];
  assert.throws(read,ResponseStreamProtocolError);
  request.tools = reply.tools = [];
  for (const field of ['parameters','output_schema']) {
    for (const flag of [true,false]) {
      settings.tools = [{type:'function',name:'title',[field]:flag}];
      assert.throws(read,ResponseStreamProtocolError);
    }
  }
  for (const count of [63,64]) {
    const defs = {};
    for (let i=0; i<count-1; i++) defs[i] = {$ref:'#/$defs/'+(i+1)};
    defs[count-1] = {type:'object'};
    settings.tools = [{...fn,parameters:{$ref:'#/$defs/0',$defs:defs}}];
    if (count === 63) assert.equal(read(),reply);
    else assert.throws(read,/capacity/);
  }
  delete request.tools;
  const call = {type:'tool_search_call',id:'q',call_id:'look',status:'completed',
    execution:'client',arguments:{query:'docs'}};
  for (const flag of [true,false]) {
    settings.tools = reply.tools = [{type:'tool_search',execution:'client',parameters:flag}];
    reply.output = [];
    assert.equal(read(),reply);
    reply.output = [call];
    if (flag) assert.equal(read(),reply);
    else assert.throws(read,/Search arguments/);
  }
});

test('registered client names', () => {
  const ref = {id:'p',version:'1'};
  const request = {input:'go',prompt:ref,tools:[],tool_choice:'auto'};
  const reply = {id:'r',object:'response',status:'completed',prompt:ref,tools:[],tool_choice:'auto',output:[]};
  const settings = {};
  const promptVersion = {...ref,object:'prompt.version',definition:{variables:{},request:settings}};
  const read = () => readResponseResource(reply,{request,promptVersion});
  for (const type of ['function','custom']) {
    const pick = {type,name:'界'.repeat(85)+'X'};
    const tool = type === 'function' ? {...pick} : {...pick,description:null,format:null};
    settings.tools = [tool];
    delete settings.tool_choice;
    assert.equal(read(),reply);
    settings.tool_choice = pick;
    assert.equal(read(),reply);
    assert.deepEqual(settings.tools[0],type === 'function' ? pick : {...pick,description:null,format:null});
    for (const bad of [null,false,{},[],'bad',{type:'unknown'},{type:'tool_search'},
        {type:'allowed_tools',mode:'auto',tools:[pick,null]},
        {...pick,name:pick.name+'X'},{...pick,name:'q4t_ns_missing'},{...pick,namespace:'docs'}]) {
      settings.tool_choice = bad;
      assert.throws(read,ResponseStreamProtocolError);
    }
  }
});

test('registered client live selection', async () => {
  const ref = {id:'p',version:'1'};
  const pick = {type:'function',name:'title'}, named = {...pick,name:'docs.title'};
  const space = {type:'namespace',name:'docs',description:'Records',tools:[pick]};
  const settings = {tools:[space],tool_choice:pick};
  const promptVersion = {...ref,object:'prompt.version',definition:{variables:{},request:settings}};
  const choice = {type:'allowed_tools',mode:'auto',tools:[named]};
  const request = {input:'go',prompt:ref,tool_choice:choice};
  const reply = {id:'r',object:'response',status:'completed',prompt:ref,tools:[space],tool_choice:choice,output:[]};
  const read = () => readResponseResource(reply,{request,promptVersion});
  assert.equal(read(),reply);
  for (const choices of [[pick,named],[{...named,type:'custom'}],[{...pick,name:'missing'}]]) {
    choice.tools = choices;
    assert.throws(read,ResponseStreamProtocolError);
  }
  choice.tools = [pick];
  request.tools = reply.tools = [space,{...space,name:'other'}];
  assert.throws(read,ResponseStreamProtocolError);
  request.tools.push({...pick,allowed_callers:['programmatic']});
  assert.throws(read,ResponseStreamProtocolError);
  request.tools[2] = pick;
  assert.equal(read(),reply);
  const stopped = new Error('SDK lookup');
  const sdk = new Proxy({}, {get() {throw stopped;}});
  reply.id = 'resp_docs';
  const lookup = toolHistory => retrieveStoredResponse(sdk,request,{responseId:reply.id,promptVersion,toolHistory});
  for (const bad of [{type:'unknown'},{...choice,tools:[]},{...choice,tools:[pick,null]},
                     {...choice,mode:'bad'},null]) {
    request.tool_choice = reply.tool_choice = bad;
    assert.throws(read,ResponseStreamProtocolError);
    await assert.rejects(lookup(),ResponseStreamProtocolError);
  }
  request.tool_choice = reply.tool_choice = choice;
  request.tools = reply.tools = [];
  const msg = {type:'message',id:'a',role:'user',content:'go'};
  const add = {type:'additional_tools',id:'a',role:'developer',tools:[{...pick,parameters:null,strict:null}]};
  for (const item of [{type:'item_reference',id:'a'},
    {type:'compaction',id:'s',encrypted_content:'q4tc1:s:q4t1:opaque'},
    {type:'reasoning',id:'z',summary:[],encrypted_content:'q4t1:opaque'}]) {
    request.input = [item];
    for (const original of [null,msg,add]) {
      const toolHistory = !original ? undefined : item.encrypted_content ?
        {sealed_prefix:{encrypted_content:item.encrypted_content,items:[original]}} : {referenced_items:[original]};
      const check = () => readResponseResource(reply,{request,promptVersion,toolHistory});
      if (original === msg) {
        assert.throws(check,ResponseStreamProtocolError);
        await assert.rejects(lookup(toolHistory),ResponseStreamProtocolError);
      } else {
        assert.equal(check(),reply);
        await assert.rejects(lookup(toolHistory),err => err === stopped);
      }
    }
  }
});

test('registered client activation', () => {
  const ref = {id:'p',version:'1'}, pick = {type:'custom',name:'title'};
  const space = {type:'namespace',name:'docs',description:'Records',tools:[pick]};
  const tools = [{...space,tools:[{...pick,defer_loading:true}]},{type:'tool_search',execution:'client'}];
  const settings = {tools};
  const promptVersion = {...ref,object:'prompt.version',definition:{variables:{},request:settings}};
  const choice = {type:'allowed_tools',mode:'auto',tools:[pick]};
  const request = {input:'go',prompt:ref,tool_choice:choice};
  const reply = {id:'r',object:'response',status:'completed',prompt:ref,tools,tool_choice:choice,output:[]};
  const args = {request,promptVersion};
  const read = () => readResponseResource(reply,args);
  assert.throws(read,ResponseStreamProtocolError);
  request.previous_response_id = reply.previous_response_id = 'prior';
  assert.equal(read(),reply);
  const items = [];
  args.toolHistory = {inherited:{previous_response_id:'prior',items}};
  assert.throws(read,ResponseStreamProtocolError);
  items.push({type:'additional_tools',role:'developer',id:'add',tools:[space]});
  assert.equal(read(),reply);
  items.push({type:'additional_tools',role:'developer',id:'change',
    tools:[{...space,tools:[{...pick,type:'function'}]}]});
  assert.throws(read,ResponseStreamProtocolError);
});

test('registered action slots', () => {
  const reply = promptFrames().at(-1).response;
  const saved = {...reply,tool_choice:'auto'};
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true,tools:reply.tools,tool_choice:'auto'};
  const settings = {...replayGeneration()};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const read = () => responseClientCalls(saved,{request,promptVersion});
  const skill = {name:'doc',description:'title',path:'docs'};
  const local = {type:'local',skills:Array(200).fill(skill)};
  const patch = {type:'apply_patch'}, program = {type:'programmatic_tool_calling'};
  const shell = {type:'shell'}, screen = {type:'computer'};
  const preview = {type:'computer_use_preview',display_width:1,display_height:Number.MAX_SAFE_INTEGER,environment:'linux'};
  for (const tool of [patch,program,shell,screen,preview,{type:'local_shell'},
    {...shell,environment:null},{...shell,environment:local},
    {...shell,environment:{type:'container_reference',container_id:'cntr_docs'}},
    {...shell,environment:{type:'container_auto',memory_limit:null}},
    {...patch,allowed_callers:['direct','programmatic']}]) {
    Object.assign(settings,{tools:[tool],tool_choice:{type:tool.type}});
    assert.deepEqual(read(),reply.output);
  }
  settings.tool_choice = 'auto';
  for (const group of [[program,program],[screen,preview],[{...screen,environment:'mac'}],
    [{...program,enabled:true}],[{type:'local_shell',allowed_callers:null}],
    [{...shell,environment:{type:'local',skills:null}}],
    [{...shell,environment:{...local,skills:[...local.skills,skill]}}],
    [{...shell,environment:{type:'container_reference',container_id:'bad'}}],
    [{...patch,allowed_callers:['direct','direct']}],[{...preview,display_height:2**53}],
    [{type:'namespace',name:'books',description:'docs',tools:[program]}]]) {
    settings.tools = group;
    assert.throws(read,ResponseStreamProtocolError);
  }
  Object.assign(settings,{tools:[screen],input:[{type:'additional_tools',role:'developer',tools:[preview]}]});
  assert.throws(read,ResponseStreamProtocolError);
});

test('registered action private shell', () => {
  const prompt = {id:'p',version:'1'};
  const policy = {type:'allowlist',allowed_domains:['docs.invalid']};
  const shell = {type:'shell',environment:{type:'container_auto',network_policy:policy}};
  const promptVersion = {...prompt,object:'prompt.version',definition:{variables:{},request:{tools:[shell]}}};
  const original = structuredClone(shell);
  original.environment.network_policy.domain_secrets = [{domain:'docs.invalid',name:'example',value:'synthetic'}];
  const request = {prompt,input:'go',tools:[original],tool_choice:'auto'};
  const reply = {id:'r',object:'response',status:'completed',prompt,tools:[shell],tool_choice:'auto',output:[]};
  const args = {request,promptVersion}, copy = structuredClone(request);
  assert.equal(readResponseResource(reply,args),reply);
  assert.deepEqual(request,copy);
  assert.throws(() => readResponseResource({...reply,tools:[original]},args),ResponseStreamProtocolError);
  promptVersion.definition.request.tools = [original];
  assert.throws(() => readResponseResource(reply,args),ResponseStreamProtocolError);
});

test('registered action container lifetime', () => {
  const prompt = {id:'p',version:'1'};
  const shell = {type:'shell',allowed_callers:['direct','programmatic']};
  const tools = [shell,{type:'programmatic_tool_calling'}];
  const direct = {type:'shell_call',id:'sh_a',call_id:'a',status:'completed',action:{commands:['read_title']},
    environment:{type:'container_reference',container_id:'cntr_a'}};
  const out = {type:'shell_call_output',id:'so_a',call_id:'a',status:'completed',
    output:[{stdout:'ok',stderr:'',outcome:{type:'exit',exit_code:0}}]};
  const run = {type:'program',id:'p',call_id:'run',code:'run()',fingerprint:'seal'};
  const caller = {type:'program',caller_id:'run'};
  // ProgramShellEnvironment takes the program item ID, not its call ID.
  const workspace = 'cntr_c067d923ad4093fc1010bc3d6d9ace3b';
  const child = {...direct,id:'sh_b',call_id:'b',caller,environment:{...direct.environment,container_id:workspace}};
  const childOut = {...out,id:'so_b',call_id:'b',caller};
  const promptVersion = {...prompt,object:'prompt.version',definition:{variables:{},request:{tools}}};
  const request = {prompt,input:'go',tool_choice:'auto',max_tool_calls:4};
  const reply = {id:'r',object:'response',status:'cancelled',prompt,tools,tool_choice:'auto',
    max_tool_calls:4,output:[direct,out,run,child,childOut]};
  const args = {request,promptVersion};
  assert.equal(readResponseResource(reply,args),reply);
  for (const wrong of ['cntr_b','cntr_a','cntr_771d551334fdaa6c28c899c7591f4a4d']) {
    child.environment.container_id = wrong;
    assert.throws(() => readResponseResource(reply,args),ResponseStreamProtocolError);
  }
  child.environment.container_id = workspace;
  run.id = 'q';
  assert.throws(() => readResponseResource(reply,args),ResponseStreamProtocolError);
  run.id = 'p';
  direct.environment.container_id = workspace;
  assert.throws(() => readResponseResource(reply,args),ResponseStreamProtocolError);
  direct.environment.container_id = 'cntr_a';
  shell.environment = {...direct.environment};
  child.environment.container_id = 'cntr_a';
  assert.equal(readResponseResource(reply,args),reply);
  delete shell.environment;
  child.environment.container_id = workspace;
  shell.allowed_callers = ['direct'];
  assert.throws(() => readResponseResource(reply,args),ResponseStreamProtocolError);
  Object.assign(reply,{status:'completed',output:[direct,out]});
  assert.equal(readResponseResource(reply,args),reply);
  shell.environment = {type:'container_reference',container_id:'cntr_b'};
  assert.throws(() => readResponseResource(reply,args),ResponseStreamProtocolError);
});

test('registered action complete history', () => {
  const prompt = {id:'p',version:'1'};
  const tool = {type:'shell',environment:{type:'local'}};
  const call = {type:'shell_call',id:'sh_a',call_id:'a',status:'completed',action:{commands:['read_title']},
    environment:{type:'local'}};
  const request = {prompt,previous_response_id:'prior',input:'go',tools:[],tool_choice:'auto'};
  const reply = {id:'r',object:'response',status:'completed',prompt,tools:[],previous_response_id:'prior',
    tool_choice:'auto',output:[call]};
  const promptVersion = {...prompt,object:'prompt.version',definition:{variables:{},request:{tools:[tool]}}};
  const args = {request,promptVersion};
  assert.equal(readResponseResource(reply,args),reply);
  const items = [];
  args.toolHistory = {inherited:{previous_response_id:'prior',items}};
  assert.throws(() => readResponseResource(reply,args),ResponseStreamProtocolError);
  items.push({type:'additional_tools',id:'more',role:'developer',tools:[tool]});
  assert.equal(readResponseResource(reply,args),reply);
});

test('registered action shell limits', () => {
  const prompt = {id:'p',version:'1'};
  const shell = {type:'shell',environment:{type:'local'}};
  const call = {type:'shell_call',id:'sh_a',call_id:'a',status:'completed',action:{commands:['read_title']},
    environment:{type:'local'}};
  const other = {...call,id:'sh_b',call_id:'b'};
  const promptVersion = {...prompt,object:'prompt.version',definition:{variables:{},request:{tools:[shell]}}};
  const request = {prompt,input:'go'};
  const reply = {id:'r',object:'response',status:'completed',prompt,tools:[shell]};
  const args = {request,promptVersion};
  const named = {type:'shell'};
  for (const [tool_choice,parallel_tool_calls,low,high] of [
    ['auto',false,0,1],['auto',true,0,2],[named,true,1,1],['required',false,1,1],
    [{type:'allowed_tools',mode:'required',tools:[named]},true,1,2]]) {
    Object.assign(request,{tool_choice,parallel_tool_calls});
    Object.assign(reply,{tool_choice,parallel_tool_calls});
    for (let n=0;n<=2;n++) {
      reply.output = [call,other].slice(0,n);
      if (n>=low && n<=high) assert.equal(readResponseResource(reply,args),reply);
      else assert.throws(() => readResponseResource(reply,args),ResponseStreamProtocolError);
    }
  }
  shell.environment = {type:'container_auto'};
  Object.assign(request,{tool_choice:'auto',parallel_tool_calls:false});
  Object.assign(reply,{tool_choice:'auto',parallel_tool_calls:false,output:[]});
  for (const row of [call,other]) {
    reply.output.push({...row,environment:{type:'container_reference',container_id:'cntr_docs'}},
      {type:'shell_call_output',id:'so_'+row.id,call_id:row.call_id,status:'completed',
        output:[{stdout:'ok',stderr:'',outcome:{type:'exit',exit_code:0}}]});
  }
  assert.equal(readResponseResource(reply,args),reply);
});

test('registered interpreter declarations', () => {
  const reply = promptFrames().at(-1).response;
  const saved = {...reply,tool_choice:'auto'};
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true,tools:reply.tools,tool_choice:'auto'};
  const choice = {type:'code_interpreter'};
  const settings = {...replayGeneration(),tool_choice:choice};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const read = () => responseClientCalls(saved,{request,promptVersion});
  const base = {...choice,container:'cntr_'+'x'.repeat(123)};
  const auto = {type:'auto',file_ids:['file_model'],network_policy:{type:'disabled'}};
  for (const container of [base.container,auto,...[null,'1g','4g','16g','64g'].map(memory_limit => ({...auto,memory_limit}))]) {
    settings.tools = [{...choice,container,allowed_callers:['direct','programmatic']}];
    const original = structuredClone(settings);
    assert.deepEqual(read(),reply.output);
    assert.deepEqual(settings,original);
  }
  for (const tools of [[],[base,base],[choice],[{...base,container:'other'}],[{...base,container:null}],
    [{...base,container:'cntr_'+'x'.repeat(124)}],[{...base,allowed_callers:['programmatic']}],
    [{...base,container:{...auto,memory_limit:'unknown'}}],[{...base,allowed_callers:[]}],
    [{...base,allowed_callers:['direct','direct']}],[{...base,allowed_callers:['other']}],
    [{type:'namespace',name:'books',description:'docs',tools:[base]}]]) {
    settings.tools = tools;
    assert.throws(read,ResponseStreamProtocolError);
  }
  settings.tools = [base];
  settings.tool_choice = {type:'allowed_tools',mode:'auto',tools:[{type:'shell'}]};
  assert.throws(read,ResponseStreamProtocolError);
});

test('registered interpreter lookup', async () => {
  const reply = promptFrames().at(-1).response;
  const choice = {type:'code_interpreter'}, base = {...choice,container:'cntr_docs'};
  const settings = {...replayGeneration(),tools:[base],tool_choice:choice};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const body = {prompt:{id:reply.prompt.id},stream:true,background:true};
  let sent = 0;
  const sdk = {responses:{retrieve:() => ++sent}};
  for (const patch of [{tools:[]},{tools:[{...base,container:'wrong'}]},
    {tools:[{...base,allowed_callers:['programmatic']}]},{tool_choice:{...choice,container:'cntr_docs'}}]) {
    await assert.rejects(retrieveStoredResponse(sdk,{...body,...patch},{responseId:reply.id,promptVersion}),
      ResponseStreamProtocolError);
  }
  assert.equal(sent,0);
});

test('registered interpreter public snapshot', () => {
  const reply = promptFrames().at(-1).response;
  const policy = {type:'allowlist',allowed_domains:['docs.invalid']};
  const tool = {type:'code_interpreter',container:{type:'auto',network_policy:policy,memory_limit:null}};
  const visible = structuredClone(tool);
  policy.domain_secrets = [{domain:'docs.invalid',name:'demo',value:'fixture'}];
  const settings = {...replayGeneration(),tools:[visible]};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true,tools:[...reply.tools,tool],tool_choice:'auto'};
  const original = structuredClone(request);
  const saved = {...reply,tool_choice:'auto',tools:[...reply.tools,visible]};
  const read = () => responseClientCalls(saved,{request,promptVersion});
  assert.deepEqual(read(),reply.output);
  assert.deepEqual(request,original);
  assert.throws(() => responseClientCalls({...saved,tools:request.tools},{request,promptVersion}),ResponseStreamProtocolError);
  settings.tools = [tool];
  assert.throws(read,ResponseStreamProtocolError);
  settings.tools = [visible];
  policy.domain_secrets[0].domain = 'other.invalid';
  assert.throws(read,ResponseStreamProtocolError);
});

test('registered interpreter container lifetime', () => {
  const prompt = {id:'p',version:'1'}, program = {type:'programmatic_tool_calling'};
  const auto = {type:'code_interpreter',container:{type:'auto'},allowed_callers:['direct','programmatic']};
  const fixed = {...auto,container:'cntr_fixed'}, tools = [program,fixed];
  const run = {type:'program',id:'p',call_id:'run',code:'run()',fingerprint:'seal'};
  const direct = {type:'code_interpreter_call',id:'ci_a',status:'completed',code:'pass',
    container_id:'cntr_a',outputs:null};
  const child = {...direct,id:'ci_p_'+'a'.repeat(56),container_id:'cntr_child'};
  const old = {...direct,id:'ci_from_input',container_id:'cntr_fixed'};
  const settings = {tools,input:[old,{type:'additional_tools',role:'developer',tools:[auto]}]};
  const promptVersion = {...prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const request = {prompt,input:'go',tool_choice:'auto',max_tool_calls:4};
  const reply = {id:'r',object:'response',status:'cancelled',prompt,tools,tool_choice:'auto',
    max_tool_calls:4,output:[direct,run,child]};
  const read = () => readResponseResource(reply,{request,promptVersion});
  assert.equal(read(),reply);
  Object.assign(reply,{status:'completed',output:[direct,{...direct,id:'ci_b'}]});
  assert.equal(read(),reply);
  reply.output[1].container_id = 'cntr_b';
  assert.throws(read,/container/);
  reply.output = reply.output.slice(1);
  assert.equal(read(),reply);
  settings.input.pop();
  assert.throws(read,/container/);
});

test('registered file search effective catalog', () => {
  const reply = promptFrames().at(-1).response;
  const saved = {...reply,tool_choice:'auto'};
  const base = {type:'file_search',vector_store_ids:['vs_docs']};
  const direct = {type:'function',name:reply.tools[0].name};
  const allow = {type:'allowed_tools',mode:'auto',tools:[{type:'file_search'},direct]};
  const settings = {...replayGeneration(),tools:[base,...reply.tools],tool_choice:allow};
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true,tools:reply.tools,tool_choice:'auto'};
  const promptVersion = {...saved.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const read = () => responseClientCalls(saved,{request,promptVersion});
  assert.deepEqual(read(),reply.output);
  delete request.tool_choice;
  saved.tool_choice = allow;
  assert.throws(read,ResponseStreamProtocolError);
  request.tool_choice = saved.tool_choice = 'auto';
  request.input = [{type:'additional_tools',role:'developer',tools:[{...base,vector_store_ids:['vs_a','vs_a']}]}];
  assert.throws(read,ResponseStreamProtocolError);
  delete request.input;
  delete request.tools;
  delete request.tool_choice;
  saved.tool_choice = allow;
  const call = {type:'tool_search_call',id:'find',execution:'client',status:'completed',
    call_id:'query',arguments:{query:'project'}};
  const found = {type:'tool_search_output',call_id:'query',tools:[base]};
  Object.assign(settings,{tools:reply.tools,input:[call,found]});
  for (const values of [{},{status:null},{status:'completed'}]) {
    Object.assign(found,values);
    assert.deepEqual(read(),reply.output);
  }
  found.status = 'incomplete';
  assert.throws(read,ResponseStreamProtocolError);
  request.tool_choice = settings.tool_choice;
  delete settings.tool_choice;
  assert.throws(read,ResponseStreamProtocolError);
  found.status = null;
  assert.deepEqual(read(),reply.output);
});

test('registered file search complete history', () => {
  const base = {type:'file_search',vector_store_ids:['vs_docs']};
  const call = {id:'fs',type:'file_search_call',status:'completed',queries:['x'],results:null};
  for (const selector of [{conversation:'conv_docs'},{previous_response_id:'previous'}]) {
    const prompt = {id:'p',version:'1'};
    const request = {...selector,input:'lookup',prompt,tools:[],tool_choice:'auto'};
    const reply = {...selector,id:'r',object:'response',status:'completed',prompt,tools:[],tool_choice:'auto',output:[call]};
    if (selector.conversation) reply.conversation = {id:'conv_docs'};
    const promptVersion = {...prompt,object:'prompt.version',definition:{variables:{},request:{tools:[base]}}};
    const opts = {request,promptVersion};
    assert.equal(readResponseResource(reply,opts),reply);
    const items = [];
    opts.toolHistory = {inherited:{...selector,items}};
    assert.throws(() => readResponseResource(reply,opts),/Undeclared file search/);
    items.push({type:'additional_tools',id:'prior',role:'developer',tools:[base]});
    assert.equal(readResponseResource(reply,opts),reply);
  }
});

test('registered file search declaration boundaries', () => {
  const reply = promptFrames().at(-1).response;
  const saved = {...reply,tool_choice:'auto'};
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true,tools:reply.tools,tool_choice:'auto'};
  const settings = replayGeneration();
  const promptVersion = {...saved.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const read = () => responseClientCalls(saved,{request,promptVersion});
  const choice = {type:'file_search'}, base = {...choice,vector_store_ids:['vs_docs']};
  const options = {ranker:'default-2024-11-15',score_threshold:1,hybrid_search:{embedding_weight:0,text_weight:1}};
  const stores = [...Array.from({length:15},(_,i) => 'vs_'+i),'vs_'+'x'.repeat(125)];
  for (const tool of [base,{...base,filters:null,vector_store_ids:[]},
    {...base,filters:{key:'approved',value:true}},
    {...base,vector_store_ids:stores,max_num_results:50,ranking_options:options}]) {
    Object.assign(settings,{tools:[tool],tool_choice:choice});
    const original = structuredClone(settings);
    assert.deepEqual(read(),reply.output);
    assert.deepEqual(settings,original);
  }
  for (const tool of [choice,{...base,vector_store_ids:null},{...base,vector_store_ids:['vs_a','vs_a']},
    {...base,vector_store_ids:[...stores,'vs_next']},{...base,vector_store_ids:['vs_'+'x'.repeat(126)]},
    {...base,vector_store_ids:['vs_bad/path']},{...base,vector_store_ids:['wrong']},
    {...base,max_num_results:0},{...base,max_num_results:51},{...base,max_num_results:1.5},
    {...base,max_num_results:true},{...base,defer_loading:false},{...base,owner:'other'},
    {...base,filters:{type:'in',key:'a',value:[true]}},{...base,filters:{type:'ne',key:'a',value:null}},
    {...base,ranking_options:null},{...base,ranking_options:{ranker:'none'}},
    {...base,ranking_options:{score_threshold:null}},{...base,ranking_options:{score_threshold:1.1}},
    {...base,ranking_options:{hybrid_search:{text_weight:1}}},
    {...base,ranking_options:{hybrid_search:{text_weight:0,embedding_weight:0}}},
    {...base,ranking_options:{hybrid_search:{text_weight:-1,embedding_weight:1}}}]) {
    settings.tools = [tool];
    assert.throws(read,ResponseStreamProtocolError);
  }
  // The original selector must stand on its own even under a live override.
  const allow = {type:'allowed_tools',mode:'auto',tools:[choice]};
  for (const [tools,tool_choice] of [[[],choice],[[base],{...choice,name:'other'}],
    [[base],{...allow,tools:[{...choice,filters:null}]}],
    [[{type:'namespace',name:'books',description:'docs',tools:[base]}],choice],
    [Array(128).fill(base),{...allow,tools:[choice,choice]}]]) {
    Object.assign(settings,{tools,tool_choice});
    assert.throws(read,ResponseStreamProtocolError);
  }
  Object.assign(settings,{tools:Array(128).fill(base),tool_choice:allow});
  assert.deepEqual(read(),reply.output);
});

test('registered MCP declaration boundaries', () => {
  const reply = promptFrames().at(-1).response;
  const saved = {...reply,tool_choice:'auto'};
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true,tools:reply.tools};
  const definition = {variables:{},request:replayGeneration()};
  const promptVersion = {...saved.prompt,object:'prompt.version',definition};
  const read = () => responseClientCalls(saved,{request,promptVersion});
  const base = {type:'mcp',server_label:'records'};
  const server = {...base,server_url:'HTTPS://[::1]:443/query?arg=1#part',server_description:'',
    require_approval:{always:{read_only:true},never:{tool_names:['find']}},
    allowed_callers:['direct','programmatic']};
  for (const tool of [server,{...base,connector_id:'connector_gmail',allowed_tools:null},
    {...base,tunnel_id:'local',allowed_callers:null,require_approval:null}]) {
    definition.request = {...replayGeneration(),tools:[tool]};
    assert.deepEqual(read(),reply.output);
  }
  for (const tool of [base,{...server,tunnel_id:'second'},{...base,connector_id:'unknown'},
    {...base,tunnel_id:'界'.repeat(86)},{...server,server_label:'界'.repeat(86)},
    {...server,authorization:'hidden'},{...server,headers:{'x-test':'hidden'}},{...server,unknown:1},
    {...server,allowed_tools:Array(257).fill('a')},{...server,allowed_tools:{read_only:null}},
    {...server,require_approval:{always:{tool_names:['']}}},{...server,allowed_callers:[]},
    {...server,server_description:'界'.repeat(21846)},{...server,defer_loading:null},
    {...server,server_url:'https://example.invalid:65536'},{...server,server_url:'https://invalid host'},
    {...server,server_url:'https://bad@host'},{...server,server_url:'ftp://example.invalid'},
    {...server,server_url:'https://[12]'},{...server,server_url:'https://example.invalid/'+'a'.repeat(8192)}]) {
    for (const group of [{tools:[tool]},{input:[{type:'additional_tools',role:'developer',tools:[tool]}]}]) {
      definition.request = {...replayGeneration(),...group};
      assert.throws(read, e => e instanceof ResponseStreamProtocolError && !e.message.includes('hidden'));
    }
  }
  for (const tools of [[server,server],[{type:'namespace',name:'books',tools:[server]}]]) {
    definition.request = {...replayGeneration(),tools};
    assert.throws(read,ResponseStreamProtocolError);
  }
});

test('registered MCP original selector and definition budget', () => {
  const reply = promptFrames().at(-1).response;
  const saved = {...reply,tool_choice:'auto'};
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true,tools:reply.tools,tool_choice:'auto'};
  const settings = replayGeneration();
  const promptVersion = {...saved.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const read = () => responseClientCalls(saved,{request,promptVersion});
  const server = {type:'mcp',server_label:'records',tunnel_id:'local',allowed_tools:{tool_names:['find']}};
  const select = {type:'mcp',server_label:'records',name:'find'};
  settings.tools = [{...server,authorization:'',headers:null}];
  settings.tool_choice = {...select,name:null};
  assert.deepEqual(read(),reply.output);
  const allow = {type:'allowed_tools',mode:'auto',tools:[select]};
  for (const choice of [{...select,name:'other'},{...select,name:''},{...select,extra:true},
    {...select,server_label:'absent'},{...allow,mode:'bad'},{...allow,extra:true},
    {...allow,tools:[{...select,name:'other'}]}]) {
    settings.tool_choice = choice;
    assert.throws(read,ResponseStreamProtocolError);
  }
  settings.tool_choice = allow;
  for (const tools of [[{...server,defer_loading:true}],[{...server,allowed_callers:['programmatic']}],
    ['records','b','c','d'].map(server_label => ({...server,server_label,server_description:'a'.repeat(65536)}))]) {
    settings.tools = tools;
    assert.throws(read,ResponseStreamProtocolError);
  }
  settings.tools = [{...server,allowed_tools:[]}];
  settings.input = [{type:'additional_tools',role:'developer',tools:[server]}];
  assert.deepEqual(read(),reply.output);
});

test('registered MCP fresh directory on an inherited turn', () => {
  const server = {type:'mcp',server_label:'project',tunnel_id:'local'};
  const listing = {id:'list',type:'mcp_list_tools',server_label:'project',
    tools:[{name:'read',input_schema:{type:'object'}}]};
  const call = {id:'call',type:'mcp_call',name:'read',server_label:'project',
    arguments:'{}',status:'completed',output:'record'};
  for (const selector of [{conversation:'conv_docs'},{previous_response_id:'previous'}]) {
    const request = {...selector,input:'lookup',tools:[server]};
    const reply = {...selector,id:'r',object:'response',status:'completed',output:[listing,call]};
    if (selector.conversation) reply.conversation = {id:'conv_docs'};
    const read = () => readResponseResource(reply,{request,toolHistory:{inherited:{...selector,items:[]}}});
    server.require_approval = 'never';
    assert.equal(read(),reply);
    server.require_approval = 'always';
    assert.throws(read,/approval mode/);
    server.require_approval = 'never';
    for (const output of [[call],[listing,call]]) {
      reply.output = output;
      server.defer_loading = true;
      assert.throws(read,/Undeclared MCP/);
      delete server.defer_loading;
    }
    reply.output = [call];
    assert.throws(read,/Unlisted MCP/);
    server.defer_loading = true;
    request.input = [{type:'additional_tools',role:'developer',tools:[{...server,defer_loading:false}]}];
    reply.output = [listing,call];
    assert.equal(read(),reply);
    delete server.defer_loading;
    request.input = 'lookup';
    reply.output = [call];
    const prior = () => readResponseResource(reply,{request,toolHistory:{inherited:{...selector,items:[listing]}}});
    assert.equal(prior(),reply);
    server.require_approval = 'always';
    assert.throws(prior,/approval mode/);
    server.require_approval = 'never';
    reply.output = [{type:'mcp_approval_request',name:'read',arguments:'{}',id:'proposal',server_label:'project'}];
    assert.equal(prior(),reply);
  }
});

test('registered MCP reference byte limits', () => {
  const reply = promptFrames().at(-1).response;
  const saved = {...reply,tool_choice:'auto'};
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true,tools:reply.tools};
  const settings = {...replayGeneration(),tools:[]};
  const promptVersion = {...saved.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  function check(groups) {
    const rows = groups.map((tools,i) => ({id:'set_'+i,type:'additional_tools',role:'developer',tools}));
    settings.input = rows.map(({id}) => ({id}));
    return responseClientCalls(saved,{request,promptVersion,toolHistory:{referenced_items:rows}});
  }
  const tools = Array.from({length:32},(_,i) => ({type:'mcp',server_label:'s'+i,
    tunnel_id:'local',server_description:'界a'.repeat(16384)}));
  const first = tools.slice(0,16), second = tools.slice(16);
  assert.deepEqual(check([first,second.slice(0,-1)]),reply.output);
  assert.deepEqual(check(Array(7).fill(first)),reply.output);
  for (const groups of [[tools],[first,second],Array(8).fill(first)]) assert.throws(() => check(groups),/capacity/);
  function trim(group,catalog,target) {
    const extra = Buffer.byteLength(JSON.stringify(catalog)) - target;
    assert.ok(extra > 0 && extra < 65536);
    group.at(-1).server_description = 'a'.repeat(65536 - extra);
  }
  trim(second,[...reply.tools,...tools],2 << 20);
  assert.deepEqual(check([first,second]),reply.output);
  second.at(-1).server_description += 'a';
  assert.throws(() => check([first,second]),/capacity/);
  trim(first,first,1 << 20);
  assert.deepEqual(check(Array(8).fill(first)),reply.output);
  const more = [...first.slice(0,-1),{...first.at(-1),server_description:first.at(-1).server_description+'a'}];
  assert.throws(() => check([...Array(7).fill(first),more]),/capacity/);

  // Only the initial active search gets an implicit execution field.
  const search = {type:'tool_search'};
  for (const initial of [true,false]) {
    saved.tools = request.tools = initial ? [...reply.tools,search] : reply.tools;
    const prefix = initial ? first : [search,...first];
    const actual = initial ? {...search,execution:'server'} : search;
    second.at(-1).server_description = 'a'.repeat(65536);
    trim(second,[...reply.tools,actual,...tools],2 << 20);
    assert.deepEqual(check([prefix,second]),reply.output);
    second.at(-1).server_description += 'a';
    assert.throws(() => check([prefix,second]),/capacity/);
    assert.deepEqual(search,{type:'tool_search'});
  }

  // The group budget uses the public copy after credential capture.
  const deferred = tools.map(t => ({...t,defer_loading:true,server_description:'a'.repeat(65536)}));
  saved.tools = [...reply.tools,...deferred];
  trim(deferred,saved.tools,2 << 20);
  request.tools = structuredClone(saved.tools);
  request.tools[1].headers = {};
  assert.deepEqual(check([[{type:'custom',name:'helper'}]]),reply.output);
  assert.deepEqual(request.tools[1].headers,{});
  for (const catalog of [saved.tools,request.tools]) catalog.at(-1).server_description += 'a';
  assert.throws(() => check([[{type:'custom',name:'helper'}]]),/capacity/);
});

test('registered MCP activation limits', () => {
  const reply = promptFrames().at(-1).response;
  const saved = {...reply,tool_choice:'auto'};
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true,tools:reply.tools};
  const settings = replayGeneration();
  const promptVersion = {...saved.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const args = {request,promptVersion};
  const read = () => responseClientCalls(saved,args);
  const tools = Array.from({length:129},(_,i) => ({type:'mcp',server_label:String(i),tunnel_id:'local'}));
  const add = tools => ({type:'additional_tools',role:'developer',tools});
  const repeated = n => Array.from({length:n},() => add(tools.slice(0,1)));
  const groups = end => [add(tools.slice(0,65)),add(tools.slice(65,end))];
  for (const rows of [repeated(128),groups(127)]) {
    settings.input = rows;
    assert.deepEqual(read(),reply.output);
  }
  for (const rows of [repeated(129),groups(129),groups(128)]) {
    settings.input = rows;
    assert.throws(read,ResponseStreamProtocolError);
  }
  // Search counts toward active slots but not expanded declarations.
  const namespace = {type:'namespace',name:'ns',description:'ok',tools:
    Array.from({length:127},(_,i) => ({type:'function',name:'f'+i}))};
  settings.input = [];
  settings.tools = [{type:'tool_search'},namespace,{...tools[0],defer_loading:true}];
  assert.deepEqual(read(),reply.output);
  for (const defer_loading of [false,true]) {
    namespace.tools.push({type:'function',name:'overflow',defer_loading});
    assert.throws(read,ResponseStreamProtocolError);
    namespace.tools.pop();
  }
  settings.tools[2].defer_loading = false;
  assert.throws(read,ResponseStreamProtocolError);
  settings.tools = tools.slice(0,128);
  settings.input = [add(tools.slice(-1))];
  assert.throws(read,ResponseStreamProtocolError);
  settings.tools = [];
  settings.input = [{id:'first'},{id:'last'}];
  const originals = groups(127).map((row,i) => ({...row,...settings.input[i]}));
  args.toolHistory = {referenced_items:originals};
  assert.deepEqual(read(),reply.output);
  originals[1].tools.push(tools[127]);
  assert.throws(read,ResponseStreamProtocolError);
});

test('registered search catalog boundaries', async () => {
  const reply = promptFrames().at(-1).response;
  const saved = {...reply,tool_choice:'auto',tools:[]};
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const call = {type:'tool_search_call',id:'find',execution:'client',status:'completed',
    call_id:'query',arguments:{query:'project'}};
  const found = {type:'tool_search_output',call_id:'query',tools:reply.tools};
  const settings = {...replayGeneration(),tools:[],input:[{id:'find'}]};
  const promptVersion = {...saved.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const toolHistory = {referenced_items:[call]}, params = {request,promptVersion,toolHistory};
  const tool = reply.tools[0], custom = {type:'custom',name:tool.name};
  const group = {type:'namespace',name:'books',description:'docs',tools:[tool]};
  const mcp = {type:'mcp',server_label:'records',server_url:'https://project.invalid/mcp'};
  let sent = 0;
  const client = {responses:{cancel:() => ++sent}};
  const sibling = {type:'function_call',name:'old',call_id:'sibling',arguments:'{}'};
  const complete = {type:'function_call_output',call_id:'sibling',output:'done'};
  for (const rows of [[sibling,found,complete],[{...sibling,async:true},found]]) {
    request.input = rows;
    assert.deepEqual(responseClientCalls(saved,params),reply.output);
  }
  request.input = [sibling,found];
  assert.throws(() => responseClientCalls(saved,params),ResponseStreamProtocolError);
  const empty = {...found,tools:[]}, config = {type:'tool_search'};
  const update = {type:'additional_tools',role:'developer',tools:[tool]};
  // Incomplete results still undergo declaration planning.
  const children = Array.from({length:128},(_,i) => ({type:'custom',name:'f'+i}));
  const partial = {...found,status:'incomplete',tools:[{...group,tools:children.slice(0,127)},mcp]};
  request.input = [partial,update];
  assert.deepEqual(responseClientCalls(saved,params),reply.output);
  partial.tools[0].tools = children;
  assert.throws(() => responseClientCalls(saved,params),/capacity/);
  for (const tail of [[empty,update],[sibling,found,{...complete,name:'old'}],
    [{...sibling,namespace:'books'},found,{...complete,namespace:'books'}]]) {
    request.input = tail;
    assert.deepEqual(responseClientCalls(saved,params),reply.output);
  }
  for (const tail of [[empty,{...update,role:'user'}],[empty,{...update,role:'system'}],
    [empty,{...update,role:null}],[empty,{...update,unknown:1}],
    [{...found,tools:[tool,config,config]}],[{...found,tools:[tool,{...config,execution:null}]}],
    [sibling,found,{...complete,type:'custom_tool_call_output'}],
    [sibling,found,complete,complete],[sibling,found,{...complete,name:'other'}],
    [sibling,found,{...complete,namespace:'books'}],[sibling,found,{...complete,output:null}],
    [sibling,found,complete,sibling,complete],[complete,found],
    [{...sibling,async:true},found,complete,complete]]) {
    request.input = tail;
    assert.throws(() => responseClientCalls(saved,params),ResponseStreamProtocolError);
    await assert.rejects(cancelBackgroundResponse(client,request,
      {responseId:reply.id,promptVersion,toolHistory}),ResponseStreamProtocolError);
  }
  request.input = [{...found,tools:[tool,group]}];
  assert.deepEqual(responseClientCalls(saved,params),reply.output);
  for (const tools of [[tool,custom],[tool,tool],[{...group,tools:[tool,custom]}],
    [group,{...group,tools:[{...custom,name:'other'}]}],[mcp,mcp]]) {
    for (const status of ['completed','in_progress','incomplete']) {
      request.input = [{...found,tools,status}];
      if (status === 'in_progress') request.input.push(found);
      await assert.rejects(cancelBackgroundResponse(client,request,
        {responseId:reply.id,promptVersion,toolHistory}),ResponseStreamProtocolError);
    }
  }
  assert.equal(sent,0);
  request.input = [{...found,tools:[tool,custom]}];
  assert.throws(() => responseClientCalls(saved,params),ResponseStreamProtocolError);
});

test('registered search inherited batch', () => {
  const reply = promptFrames().at(-1).response;
  const saved = {...reply,tool_choice:'auto',tools:[],previous_response_id:'resp_old'};
  const request = {prompt:{id:reply.prompt.id},previous_response_id:'resp_old',input:[],background:true,stream:true};
  const call = {type:'tool_search_call',id:'find',execution:'client',status:'completed',
    call_id:'query',arguments:{query:'project'}};
  const found = {type:'tool_search_output',id:'result',execution:'client',status:'completed',
    call_id:'query',tools:reply.tools};
  const message = {type:'message',id:'m',role:'user',status:'completed',content:[{type:'input_text',text:'more'}]};
  const toolHistory = {inherited:{previous_response_id:'resp_old',items:[call,message]},referenced_items:[found]};
  const settings = {...replayGeneration(),tools:[],input:[{id:'result'}]};
  const promptVersion = {...saved.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const params = {request,promptVersion,toolHistory};
  assert.deepEqual(responseClientCalls(saved,params),reply.output);
  for (const role of ['developer','system']) {
    message.role = role;
    assert.throws(() => responseClientCalls(saved,params),ResponseStreamProtocolError);
  }
});

test('only paired completed template searches supply a client tool', () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const saved = {...reply,tool_choice:'auto',tools:[]};
  const call = {type:'tool_search_call',call_id:'query',arguments:{query:'project'}};
  const found = {type:'tool_search_output',call_id:'query',tools:reply.tools};
  const definition = {variables:{},request:{...replayGeneration(),input:[call,found]}};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition};
  assert.deepEqual(responseClientCalls(saved,{request,promptVersion}),reply.output);
  const search = {type:'tool_search'};
  for (const tools of [[search,search],[{...search,execution:null}],[{...search,headers:{}}],
    [{...search,description:false}],[{...search,parameters:[]}]]) {
    definition.request.tools = tools;
    assert.throws(() => responseClientCalls({...saved,tools},{request,promptVersion}),ResponseStreamProtocolError);
  }
  delete definition.request.tools;
  for (const items of [[found],[call],[call,{...found,status:'incomplete'}],
    [call,{...found,status:'in_progress'},{...found,tools:[]}],
    [call,{...found,status:'incomplete'},found],[call,{...found,call_id:'other'}],
    [call,{...found,execution:null}]]) {
    definition.request.input = items;
    assert.throws(() => responseClientCalls(saved,{request,promptVersion}),ResponseStreamProtocolError);
  }
});

test('registered references require independent originals', () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const declaration = {type:'additional_tools',role:'developer',tools:reply.tools,id:'tools'};
  const settings = {...replayGeneration(),tools:[]};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const saved = {...reply,tool_choice:'auto',tools:[]};
  for (const ref of [{id:'tools'},{type:null,id:'tools'},{type:'item_reference',id:'tools'}]) {
    settings.input = [ref];
    assert.throws(() => responseClientCalls(reply,{request,promptVersion}),ResponseStreamProtocolError);
    const toolHistory = {referenced_items:[declaration]};
    assert.deepEqual(responseClientCalls(saved,{request,promptVersion,toolHistory}),saved.output);
    for (const referenced_items of [[],[declaration,declaration],[{...declaration,tools:[]}],
      [{...declaration,id:'other'}],[{...declaration,role:'user'}]]) {
      assert.throws(() => responseClientCalls(saved,{request,promptVersion,toolHistory:{referenced_items}}),
        ResponseStreamProtocolError);
    }
    settings.input = [ref,{type:'reasoning'}];
    assert.throws(() => responseClientCalls(reply,{request,promptVersion}),ResponseStreamProtocolError);
  }
});

test('registered reference preflight precedes lookup and cancel', async () => {
  const reply = promptFrames().at(-1).response, request = {prompt:{id:reply.prompt.id},background:true};
  const settings = {...replayGeneration(),input:[{id:'missing'}],tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const responseId = 'resp_original';
  const client = {withOptions:() => assert.fail('no transport')};
  for (const read of [retrieveStoredResponse,cancelBackgroundResponse]) {
    await assert.rejects(read(client,request,{responseId,promptVersion}),/local tool history/);
  }
  for (const key of ['followup_prompt_items','followupPromptItems','referenced_items','referencedItems',
    'parent_prompt_version','parentPromptVersion','prompt_version','promptVersion']) {
    await assert.rejects(retrieveStoredResponse(client,{...request,[key]:[]},{responseId}),ResponseStreamProtocolError);
  }
});

test('registered program projects children only as history', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const program = {type:'program',id:'p',code:'text(42)',call_id:'run',fingerprint:'opaque_fingerprint'};
  const caller = {type:'program',caller_id:'run'};
  const end = {type:'program_output',id:'po',call_id:'run',status:'completed',result:'42'};
  const patch = {type:'apply_patch_call',id:'pa',call_id:'patch',caller,status:'completed',
    operation:{type:'delete_file',path:'example'}};
  const failed = {type:'apply_patch_call_output',call_id:'patch',status:'failed',caller};
  const shell = {type:'shell_call',id:'s',call_id:'shell',caller,status:'completed',
    environment:{type:'local'},action:{commands:['read_record']}};
  const output = {type:'shell_call_output',call_id:'shell',caller,output:[
    {stdout:'old',stderr:'',outcome:{type:'exit',exit_code:0}}]};
  const rows = [program,patch,failed,shell,output,end];
  const settings = {...replayGeneration(),tools:reply.tools,input:rows};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const original = structuredClone(promptVersion);
  assert.deepEqual(responseClientCalls(reply,{request,promptVersion}),reply.output);
  assert.deepEqual(promptVersion,original);
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0,3),{request,cursor,promptVersion}),/before a terminal/);
  const auth = {scope:'program-history',key:Buffer.alloc(32,55)};
  const token = cursor.checkpoint(auth);
  assert.ok(!token.includes('opaque_fingerprint'));
  let sent = 0;
  const client = {responses:{retrieve:() => ++sent,cancel:() => ++sent}};
  for (const change of [{fingerprint:'other'},{code:'text(43)'}]) {
    settings.input = [{...program,...change},...rows.slice(1)];
    const restored = ResponseStreamCursor.fromCheckpoint(token,{responseId:reply.id,...auth});
    await assert.rejects(resumeStoredResponse(client,request,{cursor:restored,promptVersion}),/changed/);
    assert.equal(restored.checkpoint(auth),token);
  }
  for (const input of [[program,patch,end],[program,patch,{...failed,caller:null},end],
    [program,shell,{...output,caller:{type:'program',caller_id:'other'}},end],
    [program,{...patch,call_id:'run'},{...failed,call_id:'run'},end],
    [program,end,shell,output],[program,{...end,status:'failed'}]]) {
    settings.input = input;
    await assert.rejects(cancelBackgroundResponse(client,request,{responseId:reply.id,promptVersion}),
      ResponseStreamProtocolError);
  }
  assert.equal(sent,0);
});

test('registered agent and program batch order', async () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const direct = {type:'function_call',call_id:'lookup',name:'read',arguments:'{}'};
  const output = {type:'function_call_output',call_id:'lookup',output:'794'};
  const call = {type:'multi_agent_call',id:'a',call_id:'wait',action:'wait_agent',arguments:'{"target":"root/reader"}'};
  const parts = [{type:'output_text',text:'794',annotations:[]}];
  const child = {type:'message',id:'child',role:'assistant',status:'completed',
    content:[{...parts[0],logprobs:[]}],agent:{agent_name:'root/reader'}};
  const result = {type:'multi_agent_call_output',id:'b',call_id:'wait',action:'wait_agent',output:parts};
  const program = {type:'program',id:'p',code:'text(42)',call_id:'run',fingerprint:'opaque_fingerprint'};
  const end = {type:'program_output',id:'po',call_id:'run',status:'completed',result:'42'};
  const reasoning = {type:'reasoning',id:'why',summary:[]};
  const settings = {...replayGeneration(),tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  let sent = 0;
  const client = {responses:{cancel:() => ++sent}};
  function options(rows) {
    const saved = rows.filter(r => r.agent || r.type?.startsWith('multi_agent_'));
    settings.input = rows.map(r => saved.includes(r) ? {type:'item_reference',id:r.id} : r);
    return saved.length ? {promptVersion,toolHistory:{referenced_items:saved}} : {promptVersion};
  }
  const scored = {...parts[0],logprobs:[{token:'7',bytes:[55],logprob:JSON.rawJSON('-0.1'),top_logprobs:[]}]};
  for (const rows of [[direct,call,child,result,output],
    [call,{...child,content:parts},result],[call,{...child,content:[scored]},result],
    [direct,call,{role:'user',content:'go'},{...child,status:'incomplete'},result,output],
    [direct,program,end,output]])
    assert.deepEqual(responseClientCalls(reply,{request,...options(rows)}),reply.output);
  for (const rows of [[call,{role:'developer',content:'interrupt'},result],
    [direct,call,{...child,agent:{agent_name:'root/other'}},result,output],
    [call,child,{...child,id:'extra'},result],[direct,call,result,child,output],
    [direct,program,end,reasoning,output],[direct,call,result,program,end,output]])
    await assert.rejects(cancelBackgroundResponse(client,request,{responseId:reply.id,multiAgent:true,...options(rows)}),
      ResponseStreamProtocolError);
  assert.equal(sent,0);
  // The same wait targets apply to a resolved batch without a template.
  const plain = {id:'resp_docs',object:'response',status:'completed',background:true,tools:[],output:[]};
  for (const prior of [false,true]) {
    for (const [rows,valid] of [[[call,child,result],true],[[child],true],
      [[call,{...child,agent:{agent_name:'root/other'}},result],false],
      [[call,child,{...child,id:'extra'},result],false]]) {
      const body = {background:true,tools:[],input:rows.map(({id}) => ({id}))};
      if (prior) Object.assign(body,{previous_response_id:'old',input:[]});
      const toolHistory = prior ? {inherited:{previous_response_id:'old',items:rows}} : {referenced_items:rows};
      const response = prior ? {...plain,previous_response_id:'old'} : plain;
      const read = () => responseClientCalls(response,{request:body,toolHistory});
      if (valid) assert.deepEqual(read(),[]);
      else {
        assert.throws(read,ResponseStreamProtocolError);
        await assert.rejects(cancelBackgroundResponse(client,body,{responseId:plain.id,multiAgent:true,toolHistory}),
          ResponseStreamProtocolError);
      }
    }
  }
  assert.equal(sent,0);
});

test('registered program projected child result', () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const parent = {type:'program',id:'p',code:'text(42)',call_id:'run',fingerprint:'opaque_fingerprint'};
  const caller = {type:'program',caller_id:'run'};
  const end = {type:'program_output',id:'po',call_id:'run',status:'completed',result:'42'};
  const call = {type:'function_call',id:'f',call_id:'lookup',caller,name:'read',arguments:'{}',status:'completed'};
  const submitted = {type:'function_call_output',id:'r',caller,output:'794'};
  const saved = {...submitted,status:'completed',call_id:'lookup'};
  const settings = {...replayGeneration(),tools:reply.tools,input:[parent,{type:'item_reference',id:'f'},submitted,end]};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const opts = {request,promptVersion,toolHistory:{referenced_items:[call,saved]}};
  for (const value of [submitted,{...submitted,call_id:null}]) {
    settings.input[2] = value;
    assert.deepEqual(responseClientCalls(reply,opts),reply.output);
  }
  for (const originals of [[call],[call,{...saved,caller:{...caller,caller_id:'other'}}]]) {
    opts.toolHistory.referenced_items = originals;
    assert.throws(() => responseClientCalls(reply,opts),ResponseStreamProtocolError);
  }
});

test('registered agent split targets', async () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const pair = {call_id:'wait',action:'wait_agent'};
  const call = {...pair,type:'multi_agent_call',arguments:'{"target":"root/reader"}'};
  const parts = [{type:'output_text',text:'794',annotations:[]}];
  const child = {type:'message',id:'child',role:'assistant',agent:{agent_name:'root/reader'},status:'completed',content:parts};
  const result = {...pair,type:'multi_agent_call_output',output:parts};
  const second = {...call,call_id:'next'}, end = {...result,call_id:'next'};
  const ref = {type:'item_reference',id:'receipt'}, saved = {referenced_items:[{...result,id:'receipt'}]};
  const empty = {agent_name:''};
  const settings = {...replayGeneration(),tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  for (const [prefix,tail,toolHistory] of [
    [[call],[child,result]], [[call,child],[result]], [[call],[{role:'user',content:'go'},child,ref],saved],
    [[call,second],[result,child,end]], [[{...call,agent:empty}],[{...result,agent:empty}]],
    [[{...call,action:'list_agents',arguments:'{}'}],[{...result,action:'list_agents'}]],
  ]) {
    settings.input = prefix;
    request.input = tail;
    const options = {request,promptVersion,toolHistory}, before = structuredClone(options);
    assert.deepEqual(responseClientCalls(reply,options),reply.output);
    assert.deepEqual(options,before);
  }
  let sent = 0;
  const client = {responses:{cancel:() => ++sent}};
  for (const [prefix,tail,toolHistory] of [
    [[call],[]], [[call],[ref]], [[call],[ref,ref],saved],
    [[call],[{...result,action:'list_agents'}]], [[call],[{...result,call_id:'other'}]],
    [[call],[{...child,agent:{agent_name:'root/other'}},result]], [[{...call,agent:empty}],[child,result]],
    [[call],[{role:'developer',content:'go'},result]], [[call],[child,{...child,id:'other'},result]],
    [[call,child],[{...result,id:'child'}]], [[call],[result,result]], [[call,result],[result]],
    [[call],[result,call,result]], [[call],[{type:'function_call',name:'read',arguments:'{}',call_id:'wait'},result]],
    [[call],[{role:'user',content:'go'},second,result,end]],
    [[call],[ref],{referenced_items:[{...result,id:'receipt',action:'list_agents'}]}],
  ]) {
    settings.input = prefix;
    request.input = tail;
    await assert.rejects(cancelBackgroundResponse(client,request,
      {responseId:reply.id,promptVersion,toolHistory,multiAgent:true,beta:true}),ResponseStreamProtocolError);
  }
  assert.equal(sent,0);
});

test('split agent history pins the original boundary', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const call = {type:'multi_agent_call',action:'list_agents',call_id:'list',arguments:'{}'};
  const result = {type:'multi_agent_call_output',action:'list_agents',call_id:'list',output:[]};
  const settings = {...replayGeneration(),tools:reply.tools,input:[call]};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const request = {prompt:{id:reply.prompt.id},input:[result],stream:true,background:true};
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0,3),{request,cursor,promptVersion}),/before a terminal/);
  const auth = {scope:'split-agent',key:Buffer.alloc(32,115)}, token = cursor.checkpoint(auth);
  let sent = 0;
  const client = {responses:{retrieve:() => ++sent,cancel:() => ++sent}};
  for (const [prefix,input] of [[[call,result],[]],[[call],[{...result,agent:{agent_name:'root'}}]]]) {
    settings.input = prefix;
    const restored = ResponseStreamCursor.fromCheckpoint(token,{responseId:reply.id,...auth});
    await assert.rejects(resumeStoredResponse(client,{...request,input},
      {cursor:restored,promptVersion,multiAgent:true}),/changed/);
    assert.equal(restored.checkpoint(auth),token);
  }
  settings.input = [call,result];
  assert.deepEqual(responseClientCalls(reply,{request:{...request,input:null},promptVersion}),reply.output);
  const toolHistory = {inherited:{previous_response_id:'resp_old',items:[{...call,id:'prior'}]}};
  settings.input = [{role:'user',content:'continue'}];
  const owner = {...request,previous_response_id:'resp_old'};
  assert.deepEqual(responseClientCalls({...reply,previous_response_id:'resp_old'},
    {request:owner,toolHistory,promptVersion}),reply.output);
  for (const [multiAgent,old] of [[false,call],[true,{...call,action:'wait_agent'}],[true,{...call,call_id:'other'}]]) {
    toolHistory.inherited.items = [{...old,id:'prior'}];
    await assert.rejects(cancelBackgroundResponse(client,owner,
      {responseId:reply.id,promptVersion,toolHistory,multiAgent}),ResponseStreamProtocolError);
  }
  assert.equal(sent,0);
});

test('registered agent shared IDs and inherited waits', async () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const call = {type:'multi_agent_call',action:'wait_agent',call_id:'op',arguments:'{"target":"root/reader"}'};
  const result = {type:'multi_agent_call_output',action:'wait_agent',call_id:'op',output:[]};
  const mcp = {type:'mcp_call',id:'op',name:'read',server_label:'project',arguments:'{}',status:'completed',output:'title'};
  const child = {type:'message',id:'message',status:'completed',role:'assistant',agent:{agent_name:'root/reader'},
    content:[{type:'output_text',text:'794',annotations:[]}]};
  const settings = {...replayGeneration(),tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  let sent = 0;
  const client = {responses:{cancel:() => ++sent}};
  for (const [prefix,input] of [[[mcp],[call,result]],[[call,result],[mcp]]]) {
    settings.input = prefix;
    await assert.rejects(cancelBackgroundResponse(client,{...request,input},
      {responseId:reply.id,promptVersion,multiAgent:true}),ResponseStreamProtocolError);
  }
  request.input = [result];
  request.previous_response_id = 'resp_old';
  settings.input = [{role:'user',content:'go'}];
  const toolHistory = {inherited:{previous_response_id:'resp_old',items:[{...call,id:'prior'},child]}};
  assert.deepEqual(responseClientCalls({...reply,previous_response_id:'resp_old'},
    {request,toolHistory,promptVersion}),reply.output);
  for (const children of [[{...child,agent:{agent_name:'root/other'}}],[child,{...child,id:'extra'}]]) {
    toolHistory.inherited.items = [{...call,id:'prior'},...children];
    await assert.rejects(cancelBackgroundResponse(client,request,
      {responseId:reply.id,promptVersion,toolHistory,multiAgent:true}),ResponseStreamProtocolError);
  }
  assert.equal(sent,0);
});

test('registered agent local shell result alias', async () => {
  const reply = promptFrames().at(-1).response;
  const call = {type:'multi_agent_call',call_id:'list',action:'list_agents',arguments:'{}'};
  const result = {type:'multi_agent_call_output',call_id:'list',action:'list_agents',output:[]};
  const local = {type:'local_shell_call',call_id:'local',id:'l',status:'completed',
    action:{type:'exec',command:['read_record'],env:{}}};
  const legacy = {type:'local_shell_call_output',id:'local',output:'history only'};
  const body = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const settings = {...replayGeneration(),tools:reply.tools,input:[call]};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  for (const output of [legacy,{...legacy,id:'item',call_id:'local'}]) {
    const request = {...body,input:[result,local,output]};
    assert.deepEqual(responseClientCalls(reply,{request,promptVersion}),reply.output);
  }
  assert.equal(Object.hasOwn(legacy,'call_id'),false);
  let sent = 0;
  const client = {responses:{cancel:() => ++sent}};
  for (const rows of [[legacy,local],[local,{...legacy,call_id:null}],[local,{...local,id:'other',call_id:'l'},legacy],
    [local,{...legacy,call_id:'l'}],[local,legacy,{...legacy,id:'again',call_id:'local'}]]) {
    await assert.rejects(cancelBackgroundResponse(client,{...body,input:[result,...rows]},
      {responseId:reply.id,multiAgent:true,promptVersion}),ResponseStreamProtocolError);
  }
  assert.equal(sent,0);
});

test('registered agent literal requires named view before IO', async () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const pair = {call_id:'agent',action:'wait_agent'};
  const call = {...pair,type:'multi_agent_call',id:null,arguments:'{"target":"root/reader"}'};
  const parts = [{type:'output_text',text:'794',annotations:[]}];
  const child = {type:'message',id:'child',role:'assistant',agent:{agent_name:'root/reader'},status:'completed',content:parts};
  const result = {...pair,type:'multi_agent_call_output',output:parts};
  const settings = {...replayGeneration(),tools:reply.tools,input:[call,child,result]};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const before = structuredClone(promptVersion);
  assert.deepEqual(responseClientCalls(reply,{request,promptVersion}),reply.output);
  assert.deepEqual(promptVersion,before);
  let sent = 0;
  const client = {responses:{cancel:() => ++sent}};
  for (const [multiAgent,items] of [[false,[call,child,result]],[false,[child]],
    [true,[call,{...child,id:null},result]],[true,[call,child,{...result,id:'child'}]],
    [true,[call,child,{...result,action:'list_agents'}]],[true,[{...call,id:'bad id'},result]]]) {
    settings.input = items;
    await assert.rejects(cancelBackgroundResponse(client,request,{responseId:reply.id,promptVersion,multiAgent,beta:true}),
      ResponseStreamProtocolError);
  }
  assert.equal(sent,0);
});

test('registered agent reference requires selector before IO', async () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const ident = {call_id:'agent',agent:{agent_name:'root'},action:'wait_agent'};
  const call = {...ident,type:'multi_agent_call',id:'a',arguments:'{"target":"root/reader"}'};
  const result = {...ident,type:'multi_agent_call_output',id:'b',output:[{type:'output_text',text:'ok'}]};
  const toolHistory = {referenced_items:[call,result]};
  const settings = {...replayGeneration(),tools:reply.tools,input:['a','b'].map(id => ({type:'item_reference',id}))};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  assert.deepEqual(responseClientCalls(reply,{request,promptVersion,toolHistory}),reply.output);
  toolHistory.referenced_items[1] = {...result};
  delete toolHistory.referenced_items[1].agent;
  assert.deepEqual(responseClientCalls(reply,{request,promptVersion,toolHistory}),reply.output);
  let sent = 0;
  const client = {responses:{cancel:() => ++sent}};
  for (const [multiAgent,changes] of [[false,{}],[true,{action:'send_message'}],[true,{call_id:'other'}],
    [true,{agent:{agent_name:''}}]]) {
    toolHistory.referenced_items[1] = {...result,...changes};
    await assert.rejects(cancelBackgroundResponse(client,request,{responseId:reply.id,promptVersion,toolHistory,multiAgent}),
      ResponseStreamProtocolError);
  }
  assert.equal(sent,0);
});

test('registered MCP requires current approval across history', () => {
  const fixture = approvalFixture(), {proposal,call} = fixture;
  const decision = {...fixture.decision,id:'decision',request_id:'a'};
  const seal = {type:'compaction',id:'c',encrypted_content:'q4tc1:c:q4t1:opaque'};
  const prompt = {id:'pmpt_project',version:'1'};
  const request = {...fixture.request,input:'read',prompt,previous_response_id:'prev'};
  const response = {...fixture.response,prompt,previous_response_id:'prev'};
  for (const ref of [false,true]) for (const live of [false,true]) {
    let input = live ? [proposal,seal,decision] : [proposal,decision,seal];
    const options = {request};
    if (ref) {
      options.toolHistory = {referenced_items:input};
      input = input.map(r => ({type:'item_reference',id:r.id}));
    }
    options.promptVersion = {...prompt,object:'prompt.version',definition:{variables:{},request:{input}}};
    assert.throws(() => readResponseResource(response,options),ResponseStreamProtocolError);
    if (!live) {
      assert.deepEqual(readResponseResource({...response,output:[]},options).output,[]);
      assert.throws(() => readResponseResource(response,{...options,mcpApprovalRequests:[proposal]}),
        ResponseStreamProtocolError);
      continue;
    }
    options.mcpApprovalRequests = [proposal];
    assert.equal(readResponseResource(response,options),response);
    for (const output of [[],[{...call,arguments:'{}'}]])
      assert.throws(() => readResponseResource({...response,output},options),ResponseStreamProtocolError);
  }
});

test('registered MCP checks fragments and partial errors', () => {
  const {proposal, decision, request, response} = approvalFixture();
  const prompt = {id:'pmpt_project',version:'1'};
  const deny = {...decision,id:'decision',request_id:'a',approve:false};
  const seal = {type:'compaction',id:'c',encrypted_content:'q4tc1:c:q4t1:opaque'};
  const call = {...proposal,type:'mcp_call',id:'m',status:'calling',approval_request_id:'a'};
  const read = (settings,toolHistory,output=[]) => readResponseResource(
    {...response,output,prompt,previous_response_id:'prev'},
    {request:{...request,prompt,input:'read',previous_response_id:'prev'},toolHistory,
     promptVersion:{...prompt,object:'prompt.version',definition:{variables:{},request:settings}}});
  const old = {inherited:{previous_response_id:'prev',items:[proposal,{...deny,approve:true}]}};
  for (const settings of [{},{input:[]},{input:'text'},{input:[{role:'user',content:'text'}]}])
    assert.throws(() => read(settings,old,[{...call,status:'completed',output:'title'}]),ResponseStreamProtocolError);
  const saved = {sealed_prefix:{items:[proposal], encrypted_content:seal.encrypted_content}};
  read({input:[seal,call]},saved);
  assert.throws(() => read({input:[seal,{...call,name:'other'}]},saved),ResponseStreamProtocolError);
  for (const item of [call,{...call,status:'incomplete',arguments:'{"line"'}]) {
    read({input:[proposal,item]});
    for (const changed of [{...item,name:'other'},{...item,server_label:'other'},{...item,arguments:'{}'}]) {
      const rows = [proposal,changed];
      assert.throws(() => read({input:rows}),ResponseStreamProtocolError);
      assert.throws(() => read({input:rows.map(t => ({type:'item_reference',id:t.id}))},
        {referenced_items:rows}),ResponseStreamProtocolError);
    }
  }
  const noStatus = {...call,output:'title'};
  delete noStatus.status;
  for (const item of [call,noStatus])
    assert.throws(() => read({input:[proposal,deny,item,seal]}),ResponseStreamProtocolError);
  const error = {type:'mcp_tool_execution_error',content:[{type:'text',text:'offline'}]};
  const failed = {...call,status:'failed',error,output:JSON.stringify({isError:true,content:error.content})};
  for (const key of ['error','output']) {
    const row = {...failed};
    delete row[key];
    read({input:[proposal,row]});
    assert.throws(() => read({input:[proposal,{...row,[key]:null}]}),ResponseStreamProtocolError);
  }
  const http = {...call,status:'failed',error:'{"type":"http_error","code":503,"message":"offline"}'};
  assert.throws(() => read({input:[proposal,http,seal]}),ResponseStreamProtocolError);
  read({input:[proposal,{type:'item_reference',id:'m'}]},{referenced_items:[http]});
  const lossy = {...http,error:'{"type":"mcp_tool_execution_error","content":{"code":"offline","n":9007199254740993}}'};
  assert.throws(() => read({input:[proposal,{type:'item_reference',id:'m'}]},
    {referenced_items:[lossy]}),ResponseStreamProtocolError);
});

test('registered MCP binds cursor and call IDs before IO', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const proposal = {type:'mcp_approval_request',id:'ask',name:'read',server_label:'project',arguments:'{}'};
  const call = {...proposal,type:'mcp_call',id:'op',status:'completed',output:'old title'};
  const settings = {...replayGeneration(),tools:reply.tools,input:[call]};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0,3),{request,cursor,promptVersion}),/before a terminal/);
  const auth = {scope:'registered-mcp',key:Buffer.alloc(32,51)};
  const token = cursor.checkpoint(auth);
  assert.ok(!token.includes('old title'));
  let sent = 0;
  const client = {responses:{retrieve:() => ++sent,cancel:() => ++sent}};
  settings.input = [{...call,output:'new title'}];
  const restored = ResponseStreamCursor.fromCheckpoint(token,{responseId:reply.id,...auth});
  await assert.rejects(resumeStoredResponse(client,request,{cursor:restored,promptVersion}),/changed/);
  assert.equal(restored.checkpoint(auth),token);
  const fn = {type:'function_call',arguments:'{}',name:'read',call_id:'op'};
  const result = {type:'function_call_output',call_id:'op',output:'old'};
  const decision = {type:'mcp_approval_response',approval_request_id:'ask',approve:true};
  const success = {...call};
  delete success.status;
  const failure = {...success,output:null,error:{type:'http_error',code:503,message:'offline'}};
  for (const input of [[call,fn,result],[fn,result,call],[proposal,decision],
    [success,fn,result],[fn,result,success],[failure,fn,result],[fn,result,failure],
    [{...call,status:'incomplete'}],[{...call,arguments:'[]'}]]) {
    settings.input = input;
    await assert.rejects(cancelBackgroundResponse(client,request,{responseId:reply.id,promptVersion}),
      ResponseStreamProtocolError);
  }
  settings.input = [fn,result];
  for (const old of [call,success,failure,{...failure,status:'failed'}]) {
    const toolHistory = {inherited:{previous_response_id:'resp_old',items:[old]}};
    await assert.rejects(cancelBackgroundResponse(client,{...request,previous_response_id:'resp_old'},
      {toolHistory,responseId:reply.id,promptVersion}),ResponseStreamProtocolError);
  }
  assert.equal(sent,0);
});

test('registered actions only publish current calls', () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const check = {id:'safe',code:'entry',message:'confirm'};
  const computer = {type:'computer_call',call_id:'click',id:'cu',status:'completed',
    actions:[{type:'screenshot'}],pending_safety_checks:[check]};
  const screen = {type:'computer_call_output',call_id:'click',acknowledged_safety_checks:[{id:'safe'}],
    output:{type:'computer_screenshot',file_id:'file_image'}};
  const patch = {type:'apply_patch_call',call_id:'patch',id:null,status:'completed',
    operation:{type:'delete_file',path:'{{literal}}'}};
  const failed = {type:'apply_patch_call_output',call_id:'patch',status:'failed',output:null};
  const local = {type:'local_shell_call',call_id:'local',id:'l',status:'completed',
    action:{type:'exec',command:['read_record'],env:{}}};
  const legacy = {type:'local_shell_call_output',id:'local',output:'history only'};
  const shell = {type:'shell_call',call_id:'s',action:{commands:['read_record']}};
  const output = {type:'shell_call_output',call_id:'s',output:[{stdout:'old',stderr:'',outcome:{type:'exit',exit_code:0}}]};
  const settings = {...replayGeneration(),tools:reply.tools,input:[computer,patch,screen,failed,local,legacy,shell,output]};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const original = structuredClone(promptVersion);
  assert.deepEqual(responseClientCalls(reply,{request,promptVersion}),reply.output);
  assert.deepEqual(promptVersion,original);
  for (const rows of [[computer,{...screen,acknowledged_safety_checks:[]}],
    [computer,{...screen,acknowledged_safety_checks:[{...check,code:'other'}]}],
    [computer,{...screen,output:{type:'computer_screenshot'}}],
    [computer,{...screen,status:'incomplete'}],[{...computer,actions:[]},screen],
    [patch,{...output,call_id:'patch'}],[{...patch,status:'in_progress'},failed],
    [shell,{...output,caller:{type:'program',caller_id:'p'}}],
    [patch,failed,{...shell,call_id:'patch'},{...output,call_id:'patch'}],
    [local,{...legacy,id:'other'}],[local,legacy,{...local,id:'local2',call_id:'l'},{...legacy,id:'other',call_id:'l'}]]) {
    settings.input = rows;
    assert.throws(() => responseClientCalls(reply,{request,promptVersion}),ResponseStreamProtocolError);
  }
});

test('registered actions use original local result and submitted shell shape', () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const local = {type:'local_shell_call',id:'l',call_id:'c',status:'completed',
    action:{type:'exec',command:['read_record'],env:{}}};
  const result = {type:'local_shell_call_output',id:'out',output:'ok'};
  const saved = {...result,call_id:'c'};
  const shell = {type:'shell_call',call_id:'s',action:{commands:['read_record']},
    environment:{type:'local',skills:[{description:'read',name:'r',path:'/r'}]}};
  const output = {type:'shell_call_output',call_id:'s',output:[{stdout:'ok',stderr:'',outcome:{type:'exit',exit_code:0}}]};
  const settings = {...replayGeneration(),tools:reply.tools,input:[local,result,shell,output]};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const original = structuredClone(promptVersion);
  const read = (...records) => responseClientCalls(reply,{request,promptVersion,toolHistory:{referenced_items:records}});
  assert.deepEqual(read(saved),reply.output);
  assert.deepEqual(promptVersion,original);
  for (const rows of [[],[saved,saved],[{...saved,call_id:'other'}],[{...saved,output:'changed'}]])
    assert.throws(() => read(...rows),ResponseStreamProtocolError);
  for (const item of [{...result,call_id:null},{...result,id:'l'},{...result,call_id:'other'}]) {
    settings.input = [local,item];
    assert.throws(() => read(saved),ResponseStreamProtocolError);
  }
  settings.input = [shell,{...output,output:[{...output.output[0],created_by:'x'}]}];
  assert.throws(() => read(),ResponseStreamProtocolError);
});

test('registered actions pin changes before cancel or resume', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const call = {type:'shell_call',call_id:'s',action:{commands:['read_record']}};
  const out = {type:'shell_call_output',call_id:'s',output:[{stdout:'saved record',stderr:'',outcome:{type:'exit',exit_code:0}}]};
  const settings = {...replayGeneration(),tools:reply.tools,input:[call,out]};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0,3),{request,cursor,promptVersion}),/before a terminal/);
  const auth = {scope:'actions',key:Buffer.alloc(32,50)};
  const token = cursor.checkpoint(auth);
  assert.ok(!token.includes('saved record'));
  let sent = 0;
  const client = {responses:{retrieve:() => ++sent,cancel:() => ++sent}};
  out.output[0].stdout = 'changed';
  const restored = ResponseStreamCursor.fromCheckpoint(token,{responseId:reply.id,...auth});
  await assert.rejects(resumeStoredResponse(client,request,{cursor:restored,promptVersion}),/changed/);
  assert.equal(restored.checkpoint(auth),token);
  for (const rows of [[out,call],[call],[call,out,out],[call,{...out,call_id:'other'}]]) {
    settings.input = rows;
    await assert.rejects(cancelBackgroundResponse(client,request,{responseId:reply.id,promptVersion}),
      ResponseStreamProtocolError);
  }
  assert.equal(sent,0);
});

test('registered history leading compaction needs original', () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},background:true,stream:true};
  const seal = {type:'compaction',id:'cmp1',encrypted_content:'q4tc1:cmp1:q4t1:opaque'};
  const source = {id:'m',type:'message',role:'user',status:'completed',content:[{type:'input_text',text:'query'}]};
  const settings = {...replayGeneration(),tools:reply.tools,input:[seal]};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  for (const reference of [false,true]) {
    settings.input = [reference ? {id:seal.id} : seal];
    const toolHistory = reference ? {referenced_items:[seal]} : undefined;
    assert.throws(() => readResponseResource(reply,{request,promptVersion,toolHistory}),ResponseStreamProtocolError);
    const bound = {...toolHistory,sealed_prefix:{encrypted_content:seal.encrypted_content,items:[source]}};
    assert.equal(readResponseResource(reply,{request,promptVersion,toolHistory:bound}),reply);
    const previous = {previous_response_id:'resp_old'};
    const prior = {inherited:{...previous,items:[]}};
    const check = local => readResponseResource({...reply,...previous},
      {request:{...request,...previous},promptVersion,toolHistory:{...toolHistory,...local}});
    assert.ok(check({...bound,...prior}));
    prior.inherited.items = [{...source,id:'earlier'}];
    assert.ok(check(prior));
    assert.throws(() => check({...bound,...prior}),ResponseStreamProtocolError);
    bound.sealed_prefix.encrypted_content = 'other';
    assert.throws(() => readResponseResource(reply,{request,promptVersion,toolHistory:bound}),ResponseStreamProtocolError);
  }
});

test('registered history keeps call constraints', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const request = {prompt:{id:reply.prompt.id},background:true,stream:true};
  const literal = {type:'reasoning',id:'rs1',summary:[{type:'summary_text',text:'{{literal}}'}]};
  const seal = {type:'compaction',encrypted_content:'q4tc1:cmp1:q4t1:opaque'};
  const hosted = [{type:'file_search_call',id:'fs_old',status:'completed',queries:['q']},
    {type:'web_search_call',id:'ws_old',status:'failed'},
    {type:'code_interpreter_call',id:'ci_old',status:'completed',container_id:'c',code:'{{literal}}',outputs:[]}];
  for (const [item,extra] of [[literal,[]],[seal,[]],[literal,hosted],[seal,hosted]]) {
    const settings = {...replayGeneration(),tools:structuredClone(reply.tools),tool_choice:'required',
      input:[{role:'user',content:'earlier'},item,...extra]};
    const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
    assert.equal(readResponseResource(reply,{request,promptVersion}),reply);
    await readResponseTerminal(frames,{request,promptVersion});
    assert.equal(settings.input[1],item);
    settings.tool_choice = 'none';
    assert.throws(() => readResponseResource(reply,{request,promptVersion}),ResponseStreamProtocolError);
    settings.tool_choice = 'required';
    settings.tools[0].name = 'other';
    await assert.rejects(readResponseTerminal(frames,{request,promptVersion}),ResponseStreamProtocolError);
    assert.equal(readResponseResource(reply,{request:{...request,tools:reply.tools},promptVersion}),reply);
  }
  assert.ok(!Object.hasOwn(seal,'id'));
});

test('registered history reasoning cannot split parallel results', () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},background:true,stream:true};
  const reason = {type:'reasoning',id:'rs1',summary:[]};
  const calls = ['a','b'].map(call_id => ({type:'function_call',name:'old',call_id,arguments:'{}'}));
  const results = ['a','b'].map(call_id => ({type:'function_call_output',call_id,output:'done'}));
  const settings = {...replayGeneration(),tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  for (const reference of [false,true]) {
    const toolHistory = reference ? {referenced_items:[reason]} : undefined;
    for (const index of [2,4,3]) {
      settings.input = [...calls,...results];
      settings.input.splice(index,0,reference ? {id:reason.id} : reason);
      const read = () => readResponseResource(reply,{request,promptVersion,toolHistory});
      if (index === 3) assert.throws(read,ResponseStreamProtocolError);
      else assert.equal(read(),reply);
    }
  }
  const hosted = {type:'file_search_call',id:'fs_old',status:'completed',queries:['q']};
  for (const separate of [hosted,{role:'user',content:'steering'}]) {
    settings.input = [...calls,separate,reason,...results];
    assert.throws(() => readResponseResource(reply,{request,promptVersion}),ResponseStreamProtocolError);
  }
  settings.input = [...calls,hosted,...results,reason];
  assert.equal(readResponseResource(reply,{request,promptVersion}),reply);
  const discovery = [{type:'tool_search_call',call_id:'s',arguments:{}},hosted,
    {type:'tool_search_output',call_id:'s',tools:[]}];
  const fresh = [calls[1],reason,results[1]];
  const previous = {previous_response_id:'resp_old'};
  for (const batch of [discovery,[hosted,calls[0],results[0]]]) {
    settings.input = [...batch,...fresh];
    assert.equal(readResponseResource(reply,{request,promptVersion}),reply);
    settings.input = fresh;
    const items = batch.map((row,i) => ({...row,id:'item_'+i,status:'completed'}));
    const toolHistory = {inherited:{...previous,items}};
    const resource = {...reply,...previous};
    assert.equal(readResponseResource(resource,{request:{...request,...previous},promptVersion,toolHistory}),resource);
  }
  const items = [discovery[0],calls[0],discovery[2]].map((row,i) => ({...row,id:'item_'+i,status:'completed'}));
  settings.input = [reason];
  assert.throws(() => readResponseResource({...reply,...previous},{request:{...request,...previous,input:[results[0]]},
    promptVersion,toolHistory:{inherited:{...previous,items}}}),ResponseStreamProtocolError);
});

test('registered history before lookup and cancel', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const request = {prompt:{id:reply.prompt.id},background:true,stream:true};
  const reason = {type:'reasoning',id:'rs1',summary:[{type:'summary_text',text:'retained'}]};
  const seal = {type:'compaction',encrypted_content:'q4tc1:cmp1:q4t1:opaque'};
  const search = {type:'file_search_call',id:'fs1',status:'completed',queries:['q']};
  const settings = {...replayGeneration(),tools:reply.tools,input:[{role:'user',content:'query'},reason,seal,search]};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0,3),{request,cursor,promptVersion}),/before a terminal/);
  const auth = {scope:'history',key:Buffer.alloc(32,50)};
  const token = cursor.checkpoint(auth);
  assert.ok(!token.includes('retained'));
  const client = {responses:{retrieve:() => assert.fail('unexpected lookup'),cancel:() => assert.fail('unexpected cancel')}};
  for (const change of [[seal,reason,search],[{...reason,summary:[]},seal,search],
    [reason,seal,{...search,queries:['other']}],[reason,{...seal,encrypted_content:'q4tc1:cmp1:q4t1:other'},search]]) {
    const edited = structuredClone(promptVersion);
    edited.definition.request.input.splice(1,3,...change);
    const restored = ResponseStreamCursor.fromCheckpoint(token,{responseId:reply.id,...auth});
    await assert.rejects(resumeStoredResponse(client,request,{cursor:restored,promptVersion:edited}),/changed/);
    assert.equal(restored.checkpoint(auth),token);
  }
  for (const row of [{type:'unknown'},{...search,id:'extra',queries:0},
    {...reason,tools:[]},{...reason,id:'cmp1'},{...seal,id:'wrong'},
    {...reason,summary:[{type:'input_text',text:'wrong'}]},{type:'item_reference',id:'unresolved'}]) {
    const edited = structuredClone(promptVersion);
    edited.definition.request.input[1] = row;
    await assert.rejects(cancelBackgroundResponse(client,request,{responseId:reply.id,promptVersion:edited}),
      ResponseStreamProtocolError);
  }
});

test('registered selection retained responses', async () => {
  const samples = {'access-program-business-20261110':['explicit','implicit','standard','fallback'],
    'prompt-cache-business-20261110':['hit','target'],'compaction-business-20261109':['automatic']};
  for (const [kind,names] of Object.entries(samples)) {
    const folder = new URL('../../docs/evidence/serve-'+kind+'/', import.meta.url);
    for (const name of names) {
      const request = JSON.parse(readFileSync(new URL(name+'.request.json',folder),'utf8')).request;
      const wire = readFileSync(new URL(name+'.wire',folder),'utf8');
      const frames = wire.split(/\r?\n/).filter(l => l.startsWith('data: {')).map(l => JSON.parse(l.slice(5)));
      const result = frames.length ? frames.at(-1).response : JSON.parse(wire);
      assert.equal(readResponseResource(result,{request}),result);
      const fields = ['prompt_cache_key','prompt_cache_retention','prompt_cache_options',
        'context_management','access_programs'];
      const settings = {};
      for (const k of fields) if (Object.hasOwn(request,k)) {
        settings[k] = request[k];
        delete request[k];
      }
      const promptVersion = {id:'pmpt_selection',object:'prompt.version',version:'1',
        definition:{variables:{},request:settings}};
      request.prompt = {id:promptVersion.id};
      for (const snapshot of frames.length ? frames.map(e => e.response).filter(Boolean) : [result]) {
        snapshot.prompt = {...request.prompt,version:'1'};
      }
      assert.equal(readResponseResource(result,{request,promptVersion}),result);
      if (frames.length) await readResponseTerminal(frames,{request,promptVersion});
      if (['explicit','hit'].includes(name)) {
        const fields = name === 'explicit' ? [['access_programs','q4t_access_program']] :
          [['prompt_cache_key'],['prompt_cache_retention'],['prompt_cache_options']];
        for (const omitted of fields) {
          const other = {...result};
          delete other.created_at;
          for (const key of omitted) delete other[key];
          assert.throws(() => readResponseResource(other,{request,promptVersion}),ResponseStreamProtocolError);
        }
      }
      if (name === 'implicit') {
        settings.access_programs = {cyber:'standard'};
        assert.throws(() => readResponseResource(result,{request,promptVersion}),/access selection/);
        const override = {...request,access_programs:{}};
        assert.equal(readResponseResource(result,{request:override,promptVersion}),result);
        const missing = {...result,model_extra:{q4t_access_program:result.q4t_access_program}};
        delete missing.q4t_access_program;
        assert.throws(() => readResponseResource(missing,{request:override,promptVersion}),/access selection/);
      }
      if (name === 'standard') {
        // No operator policy is required for an explicit standard selection.
        delete result.q4t_access_program;
        assert.equal(readResponseResource(result,{request,promptVersion}),result);
      }
    }
  }
});

test('registered selection partial progress', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response, first = frames[0];
  const request = {prompt:{id:reply.prompt.id},background:true,stream:true};
  const settings = {...replayGeneration(),tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const {id,status} = first.response;
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal([{...first,response:{id,status}}],
    {request,cursor,promptVersion}),/before a terminal/);
  assert.equal(cursor.response_id,reply.id);
  const projected = {id,status,access_programs:{cyber:'daybreak_blue'},q4t_access_program:{
    authority:'q4t-local',treatment:'operator_system_instructions',backend_model:reply.model,policy_sha256:'a'.repeat(64)}};
  const other = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal([{...first,response:projected}],
    {request,cursor:other,promptVersion}),/access selection/);
  assert.equal(other.response_id,null);
});

test('registered selection resume and cancel', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const request = {prompt:{id:reply.prompt.id},background:true,stream:true};
  for (const frame of frames) if (frame.response) {
    Object.assign(frame.response,{prompt_cache_key:'my-key',prompt_cache_retention:'in-memory',
      prompt_cache_options:{mode:'implicit',ttl:'30m'},access_programs:{cyber:'standard'}});
  }
  const settings = {...replayGeneration(),tools:reply.tools,prompt_cache_key:'my-key',
    prompt_cache_retention:'in_memory',access_programs:{cyber:'standard'},
    context_management:[{type:'compaction',compact_threshold:128}]};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0,3),{request,cursor,promptVersion}),/before a terminal/);
  const auth = {scope:'test',key:Buffer.alloc(32,121)};
  const token = cursor.checkpoint(auth);
  assert.ok(!token.includes('my-key'));
  let sent = 0;
  const client = {responses:{retrieve:() => assert.fail('unexpected lookup'),cancel:() => {
    sent++;
    settings.prompt_cache_key = 'other';
    return {...reply,prompt_cache_key:'other'};
  }}};
  for (const change of [{prompt_cache_key:'new'},{prompt_cache_retention:'24h'},
    {access_programs:{}},{context_management:[{type:'compaction'}]}]) {
    const edited = structuredClone(promptVersion);
    Object.assign(edited.definition.request,change);
    const restored = ResponseStreamCursor.fromCheckpoint(token,{responseId:reply.id,...auth});
    await assert.rejects(resumeStoredResponse(client,request,{cursor:restored,promptVersion:edited}),/changed/);
    assert.equal(restored.checkpoint(auth),token);
  }
  const options = {responseId:reply.id,promptVersion};
  for (const change of [{prompt_cache_key:2},{prompt_cache_retention:'30m'},{access_programs:null},
    {access_programs:{cyber:null}},{context_management:{}},
    {context_management:[{type:'compaction',compact_threshold:2147483648}]}]) {
    await assert.rejects(cancelBackgroundResponse(client,{...request,...change},options),ResponseStreamProtocolError);
  }
  assert.equal(sent,0);
  await assert.rejects(cancelBackgroundResponse(client,request,options),/cache key/);
  assert.equal(sent,1);
});

test('registered moderation prewarm with reasoning', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  for (const frame of frames) if (frame.response) {
    frame.response.prompt_cache_options = {mode:'implicit',ttl:'30m'};
    frame.response.prompt_cache_retention = 'in_memory';
  }
  const request = {prompt:{id:reply.prompt.id},tools:reply.tools,background:true,stream:true,moderation:null};
  const input = [{role:'user',content:'query'},
    {type:'reasoning',id:'rs_a',summary:[],content:[{type:'reasoning_text',text:'read'}]},
    {role:'assistant',content:'ok'}];
  const settings = {...replayGeneration(),input,prompt_cache_options:{prewarm:true}};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const override = {...request,prompt_cache_options:{}};
  assert.equal(readResponseResource(reply,{request:override,promptVersion}),reply);
  await readResponseTerminal(frames,{request:override,promptVersion});
  assert.throws(() => readResponseResource(reply,{request,promptVersion}),/prewarm/);
  await assert.rejects(readResponseTerminal(frames,{request,promptVersion}),/prewarm/);
});

test('registered moderation retained receipts', () => {
  const folder = new URL('../../docs/evidence/serve-moderation-business-20261110/', import.meta.url);
  for (const name of ['tool','input_block','output_block','score','score-failure','prewarm']) {
    const body = JSON.parse(readFileSync(new URL(name+'.request.json',folder),'utf8')).request;
    const wire = readFileSync(new URL(name+'.wire',folder),'utf8');
    const result = wire.startsWith('{') ? JSON.parse(wire) : wire.split(/\r?\n/).filter(l => l.startsWith('data: {'))
      .map(l => JSON.parse(l.slice(5))).filter(e => e.response).at(-1).response;
    assert.equal(readResponseResource(result,{request:body}),result);
    // Keep the recorded reports and cost. Move only the request policy.
    const settings = {};
    for (const k of ['moderation','prompt_cache_options']) if (Object.hasOwn(body,k)) {
      settings[k] = body[k];
      delete body[k];
    }
    const promptVersion = {id:'pmpt_review',object:'prompt.version',version:'1',definition:{variables:{},request:settings}};
    body.prompt = {id:promptVersion.id};
    result.prompt = {...body.prompt,version:promptVersion.version};
    assert.equal(readResponseResource(result,{request:body,promptVersion}),result);
    for (const k of ['moderation','q4t_moderation_usage']) {
      const other = {...result};
      delete other[k];
      assert.throws(() => readResponseResource(other,{request:body,promptVersion}),ResponseStreamProtocolError);
    }
    if (name === 'score') {
      const other = {...result,prompt_cache_options:{mode:'explicit',ttl:'12h'}};
      assert.throws(() => readResponseResource(other,{request:body,promptVersion}),ResponseStreamProtocolError);
      delete other.prompt_cache_options;
      assert.throws(() => readResponseResource(other,{request:body,promptVersion}),ResponseStreamProtocolError);
    }
    if (name === 'prewarm') {
      for (const cache of [{},{mode:'explicit',ttl:'12h',prewarm:true}]) {
        const other = {...result,prompt_cache_options:cache};
        assert.throws(() => readResponseResource(other,{request:body,promptVersion}),ResponseStreamProtocolError);
      }
      const bare = {...result};
      delete bare.moderation;
      delete bare.q4t_moderation_usage;
      const request = {...body,moderation:null};
      assert.equal(readResponseResource(bare,{request,promptVersion}),bare);
      bare.usage = {...bare.usage,output_tokens:1,total_tokens:bare.usage.total_tokens+1};
      assert.throws(() => readResponseResource(bare,{request,promptVersion}),/prewarm/);
      Object.assign(bare,{status:'incomplete',completed_at:null,incomplete_details:{reason:'max_output_tokens'}});
      assert.throws(() => readResponseResource(bare,{request,promptVersion}),/prewarm/);
    }
  }
});

test('registered moderation binds before resume and cancel', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const settings = {...replayGeneration(),tools:reply.tools,moderation:{model:'local'}};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0,3),{request,cursor,promptVersion}),/before a terminal/);
  const auth = {scope:'fixture',key:Buffer.alloc(32)};
  const token = cursor.checkpoint(auth);
  let sent = 0;
  const client = {responses:{retrieve:() => assert.fail('unexpected lookup'),cancel:() => {
    sent++;
    settings.moderation = null;
    return reply;
  }}};
  for (const change of [{moderation:null},{moderation:{model:'other'}},
    {moderation:{model:'local',policy:{output:{mode:'block'}}}},{prompt_cache_options:{prewarm:true}}]) {
    const edited = structuredClone(promptVersion);
    Object.assign(edited.definition.request,change);
    const restored = ResponseStreamCursor.fromCheckpoint(token,{responseId:reply.id,...auth});
    await assert.rejects(resumeStoredResponse(client,request,{cursor:restored,promptVersion:edited}),/changed/);
    assert.equal(restored.checkpoint(auth),token);
  }
  const options = {responseId:reply.id,promptVersion};
  for (const change of [{moderation:{}},{moderation:{model:'local',policy:{input:{}}}},
    {prompt_cache_options:{prewarm:null}}]) {
    await assert.rejects(cancelBackgroundResponse(client,{...request,...change},options),ResponseStreamProtocolError);
  }
  assert.equal(sent,0);
  await assert.rejects(cancelBackgroundResponse(client,request,options),/Missing requested moderation/);
  assert.equal(sent,1);
});

test('registered generation binds cursor before lookup', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const settings = {...replayGeneration(),model:reply.model,tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0,3),{request,cursor,promptVersion}),/before a terminal/);
  const auth = {key:Buffer.alloc(32,1),scope:'test'};
  const token = cursor.checkpoint(auth);
  assert.ok(!token.includes(reply.model));
  const original = structuredClone(promptVersion);
  const client = {responses:{retrieve:() => assert.fail('unexpected transport')}};
  for (const change of [{max_output_tokens:193},{temperature:1},{model:'other'},
    {instructions:'other'},{top_p:.5},{reasoning:{effort:'max'}},{truncation:'auto'},{input:'other'}]) {
    const edited = structuredClone(promptVersion);
    Object.assign(edited.definition.request,change);
    const restored = ResponseStreamCursor.fromCheckpoint(token,{responseId:reply.id,...auth});
    await assert.rejects(resumeStoredResponse(client,request,{cursor:restored,promptVersion:edited}),/changed/);
    assert.equal(restored.checkpoint(auth),token);
  }
  assert.equal(await readResponseTerminal(frames.slice(3),{request,cursor,promptVersion}),reply);
  assert.deepEqual(promptVersion,original);
  assert.equal(Object.hasOwn(request,'model'),false);
});

test('registered generation template binding', async () => {
  const prompt = {id:'p',version:'1'};
  const request = {prompt,input:'ok',tools:[],background:true,instructions:null};
  const reply = {prompt,id:'resp_docs',object:'response',status:'completed',background:true,
    tools:[],instructions:null,output:[]};
  const promptVersion = {id:'p',version:'1',object:'prompt.version'};
  const client = new Proxy({}, {get() { assert.fail('unexpected SDK access'); }});
  async function check(definition, ok = false, variables = {}) {
    prompt.variables = variables;
    promptVersion.definition = definition;
    const before = structuredClone([request,reply,promptVersion]);
    const read = () => readResponseResource(reply,{request,promptVersion});
    if (ok) assert.equal(read(),reply);
    else {
      assert.throws(read,ResponseStreamProtocolError,JSON.stringify(definition).slice(0,160));
      for (const method of [retrieveStoredResponse,cancelBackgroundResponse]) {
        await assert.rejects(method(client,request,{responseId:reply.id,promptVersion}),ResponseStreamProtocolError);
      }
    }
    assert.deepEqual([request,reply,promptVersion],before);
  }

  for (const source of [{request:{},variables:{},extra:1},{request:{},variables:null},
    {api:null,request:{},variables:{}}]) await check(source);
  for (const settings of [{stream:false},{store:null},{previous_response_id:'r'},
    {input:'{{bad}}'},{instructions:'{{bad}}'},{input:'{{bad'}]) await check({request:settings,variables:{}});
  await check({request:{input:null,instructions:null},variables:{}},true);
  await check({request:{top_logprobs:0}},true,{x:'historical'});
  const part = {type:'input_text',text:'{{a}}'}, boundary = {mode:'explicit',ttl:'30m'};
  const values = {a:{...part,text:'{{literal}}'},b:'你好',image:{type:'input_image',detail:'auto',file_id:'file_123'},
    file:{type:'input_file',file_id:'file_456'}};
  const kinds = {a:'input_text',b:'string',image:'input_image',file:'input_file'};
  const row = {role:'user',content:[{...part,prompt_cache_breakpoint:boundary},{...part,text:'{{ b }}{{image}}{{file}}'}]};
  const source = {request:{input:[row],instructions:'{{ b }}'},variables:kinds};
  await check(source,true,values);
  for (const [key,change] of [['image',{image_url:'https://example.org/a'}],['file',{file_id:null}],
    ['a',{extra:null}],['a',{prompt_cache_breakpoint:{...boundary,ttl:'12h'}}]]) {
    await check(source,false,{...values,[key]:{...values[key],...change}});
  }
  await check({...source,request:{...source.request,instructions:'{{image}}'}},false,values);
  await check({...source,request:{input:'{{ a }}{{ b }}{{image}}'}},false,values);
  await check({request:{input:'{{\tb}}'},variables:{b:'string'}},false,{b:'ok'});
  await check({request:{input:'{{b}}'.repeat(1024)},variables:{b:'string'}},true,{b:''});
  await check({request:{input:'{{b}}'.repeat(1025)},variables:{b:'string'}},false,{b:''});
  const out = {type:'output_text',text:'你{{literal}}',annotations:[]};
  const assistant = {id:'msg_1',type:'message',status:'completed',role:'assistant',content:[out]};
  await check({request:{input:[assistant]},variables:{}},true);
  await check({request:{input:[assistant]},variables:{literal:'string'}},false,{literal:'unscanned'});
  const link = {type:'url_citation',title:'',url:'https://example.org',start_index:0.0,end_index:1.0};
  const path = {type:'file_path',file_id:'file_1',index:1.0};
  for (const [annotation,valid] of [[path,true],[link,true],[{...path,index:true},false],
    [{...path,index:0.5},false],[{...link,start_index:1.0},false],[{...link,end_index:2.0},false]]) {
    const item = {...assistant,content:[{...out,text:'你',annotations:[annotation]}]};
    await check({request:{input:[item]},variables:{}},valid);
  }
  const ref = {type:'file_path',file_id:'file_1',index:out.text.length+1};
  for (const invalid of [{role:'user',phase:'final_answer',content:'text'},{role:'assistant',content:null},
    {role:'system',type:null,content:'x'},{role:'tool',content:'x'},
    {role:'user',content:[{...part,text:'x',extra:1}]},{role:'user',content:[{...part,text:'x',prompt_cache_breakpoint:null}]},
    {...assistant,content:[out,{...part,text:'x'}]},{...assistant,content:[{...out,annotations:[ref]}]}]) {
    await check({request:{input:[invalid]},variables:{}});
  }
});

test('registered generation override checks original limits', () => {
  const prompt = {id:'p',version:'1'};
  const request = {prompt,input:'ok',tools:[],top_logprobs:null,include:null,parallel_tool_calls:true,max_tool_calls:null};
  const reply = {prompt,id:'resp_docs',object:'response',status:'completed',tools:[],output:[],
    top_logprobs:0,parallel_tool_calls:true,max_tool_calls:null};
  const promptVersion = {...prompt,object:'prompt.version',definition:{variables:{}}};
  for (const [name,bad,good] of [['include',['unregistered'],['web_search_call.results']],
    ['top_logprobs',21,20],['parallel_tool_calls',1,false],['max_tool_calls',0,2147483647]]) {
    const settings = promptVersion.definition.request = {[name]:good};
    const read = () => readResponseResource(reply,{request,promptVersion});
    assert.equal(read(),reply);
    settings[name] = bad;
    assert.throws(read,ResponseStreamProtocolError,name);
  }
});

test('retained message history', async () => {
  const reply = {id:'resp_docs',object:'response',status:'completed',background:true,tools:[],output:[]};
  const image = {type:'input_image',detail:'auto',image_url:'https://example.org/pic'};
  const text = {type:'input_text',text:'read'}, file = {type:'input_file',file_id:'file_1'};
  const ref = {type:'file_path',file_id:'file_2',index:1};
  const output = {type:'output_text',text:'你',annotations:[ref]};
  const source = {type:'message',id:'msg',status:'completed',role:'user',content:[text]};
  const assistant = {...source,role:'assistant',content:[output]};
  const score = {bytes:[1],token:'x',logprob:JSON.rawJSON('-0.250000000000000000000000000001'),top_logprobs:[]};
  const row = {...assistant,content:[{...output,logprobs:[score]}]};
  const seal = {type:'compaction',id:'c',encrypted_content:'q4tc1:c:q4t1:opaque'};
  const accepted = [source,assistant,{...source,content:[image,file]},row,
    {...assistant,phase:'final_answer'},{...assistant,agent:{agent_name:'root/reader'}}];
  const bad = [{...source,content:null},{...source,role:null},{...source,role:'tool'},
    {...source,type:null},{...source,phase:'final_answer'},{...source,extra:'x'},
    {...source,status:null},{...source,content:[{...image,file_id:'file_x'}]},
    {...source,content:[{...file,file_id:null}]},{...source,content:[output]},
    {...assistant,content:[{...output,annotations:[{...ref,index:2}]}]},
    {...assistant,content:[text,output]},{...assistant,agent:{other:true}},
    {...assistant,content:[{type:'output_text',text:'x',logprobs:[{logprob:-0.25}]}]},
    {...assistant,content:[{...output,logprobs:[{logprob:-0.25}]}]},
    {...assistant,content:[{...output,annotations:[{...ref,index:JSON.rawJSON('1.0000000000000000001')}]}]},
    {...assistant,content:[{...output,logprobs:[{...score,logprob:JSON.rawJSON('1e-500')}]}]}];
  for (const value of ['-0e-400','-5e-324','-1e-400','-1e400']) {
    const list = ['-0e-400','-5e-324'].includes(value) ? accepted : bad;
    const logprob = JSON.rawJSON(value);
    for (const entry of [{...score,logprob},{...score,top_logprobs:[{bytes:[1],token:'x',logprob}]}])
      list.push({...assistant,content:[{...output,logprobs:[entry]}]});
  }
  for (const name of ['role','content','status','type']) {
    const copy = {...source};
    delete copy[name];
    bad.push(copy);
  }
  const masked = {...source,content:[{...image,image_url:null}]};
  const client = new Proxy({}, {get() { assert.fail('unexpected SDK access'); }});
  for (const path of ['reference','previous_response_id','conversation','seal']) {
    const items = [], request = {background:true,tools:[],input:'read'}, response = {...reply};
    let toolHistory;
    if (path === 'reference') {
      request.input = [{id:'msg'}];
      toolHistory = {referenced_items:items};
    } else if (path === 'seal') {
      request.input = [seal];
      toolHistory = {sealed_prefix:{encrypted_content:seal.encrypted_content,items}};
    } else {
      request[path] = 'old';
      response[path] = path === 'conversation' ? {id:'old'} : 'old';
      toolHistory = {inherited:{[path]:'old',items}};
    }
    const opts = {request,toolHistory};
    if (path === 'previous_response_id' || path === 'conversation') {
      const sealed = {...toolHistory,sealed_prefix:{encrypted_content:seal.encrypted_content,items:[source]}};
      items.push(seal);
      assert.equal(readResponseResource(response,{request,toolHistory:sealed}),response);
      for (const wrong of [{...seal,id:null},{...seal,id:'other'},{...seal,encrypted_content:'other'}]) {
        items.splice(0,items.length,wrong);
        sealed.sealed_prefix.encrypted_content = wrong.encrypted_content;
        assert.throws(() => readResponseResource(response,{request,toolHistory:sealed}),ResponseStreamProtocolError);
        items.unshift(source);
        assert.throws(() => readResponseResource(response,opts),ResponseStreamProtocolError);
      }
      items.splice(0,items.length,source,seal);
      assert.equal(readResponseResource(response,opts),response);
      items.splice(0,items.length,{type:'reasoning',summary:[],encrypted_content:'q4t1:next'});
      sealed.sealed_prefix.encrypted_content = 'q4t1:next';
      assert.throws(() => readResponseResource(response,{request,toolHistory:sealed}),ResponseStreamProtocolError);
      items[0].id = 'next';
      assert.equal(readResponseResource(response,{request,toolHistory:sealed}),response);
      items.length = 0;
    }
    for (const malformed of path === 'reference' ? [source,[]] : [source]) {
      const broken = structuredClone(toolHistory);
      if (path === 'reference') broken.referenced_items = malformed;
      else (broken.sealed_prefix ?? broken.inherited).items = malformed;
      for (const method of [retrieveStoredResponse,recoverStoredResponse]) {
        const flags = method === recoverStoredResponse ? lookup : {responseId:reply.id};
        await assert.rejects(method(client,request,{toolHistory:broken,...flags}),ResponseStreamProtocolError);
      }
    }
    for (const item of [...accepted,...(path === 'reference' ? [] : [masked])]) {
      items[0] = item;
      const original = JSON.stringify(opts);
      assert.equal(readResponseResource(response,opts),response);
      assert.equal(JSON.stringify(opts),original);
    }
    for (const item of [...bad,...(path === 'reference' ? [masked] : [])]) {
      items[0] = item;
      const original = JSON.stringify(opts);
      assert.throws(() => readResponseResource(response,opts),ResponseStreamProtocolError,path+original);
      for (const method of [retrieveStoredResponse,cancelBackgroundResponse,recoverStoredResponse]) {
        const flags = method === recoverStoredResponse ? lookup : {responseId:reply.id};
        await assert.rejects(method(client,request,{toolHistory,beta:true,multiAgent:true,...flags}),
          ResponseStreamProtocolError);
      }
      assert.equal(JSON.stringify(opts),original);
    }
  }
  for (const inherited of [false,true]) {
    const seal = {type:'compaction',encrypted_content:'q4tc1:msg:q4t1:opaque'};
    const request = {background:true,tools:[],input:[{id:'msg'},seal]}, response = {...reply};
    let toolHistory = {referenced_items:[source]};
    if (inherited) {
      request.input = [seal];
      response.previous_response_id = request.previous_response_id = 'resp_prior';
      toolHistory = {inherited:{previous_response_id:'resp_prior',items:[source]}};
    }
    assert.throws(() => responseClientCalls(response,{request,toolHistory}),ResponseStreamProtocolError);
    await assert.rejects(retrieveStoredResponse(client,request,{responseId:reply.id,toolHistory}),
      ResponseStreamProtocolError);
    seal.encrypted_content = 'q4tc1:other:q4t1:opaque';
    assert.equal(readResponseResource(response,{request,toolHistory}),response);
  }
});

test('retained message tool and resume', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const part = {type:'input_image',detail:'auto',image_url:'https://example.org/docs'};
  const original = {type:'message',id:'msg',role:'user',status:'completed',content:[part]};
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true,input:'go'};
  const settings = {...replayGeneration(),tools:reply.tools,input:[{id:'msg'}]};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const opts = {promptVersion,toolHistory:{referenced_items:[original]}};
  assert.deepEqual(responseClientCalls(reply,{request,...opts}),reply.output);
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0,3),{request,...opts,cursor}),/before a terminal/);
  const auth = {key:Buffer.alloc(32,1),scope:'retained'};
  const token = cursor.checkpoint(auth), url = part.image_url;
  part.image_url = null;
  assert.throws(() => responseClientCalls(reply,{request,...opts}),ResponseStreamProtocolError);
  const client = new Proxy({}, {get() { assert.fail('unexpected SDK access'); }});
  await assert.rejects(resumeStoredResponse(client,request,{cursor,...opts}),/changed/);
  assert.equal(cursor.checkpoint(auth),token);
  part.image_url = url;
  assert.equal(await readResponseTerminal(frames.slice(3),{request,...opts,cursor}),reply);
});

test('submitted message sources', async () => {
  const request = {background:true,tools:[]};
  const reply = {id:'resp_docs',object:'response',status:'completed',background:true,tools:[],output:[]};
  const image = {type:'input_image',detail:'auto',image_url:'https://example.org/img'};
  const file = {type:'input_file',file_id:'file_1'};
  const text = {type:'input_text',text:'{{literal}}',prompt_cache_breakpoint:{mode:'explicit',ttl:'30m'}};
  const ref = {type:'file_path',file_id:'file_1',index:1.0};
  const output = {type:'output_text',text:'你',annotations:[ref]};
  const assistant = {type:'message',role:'assistant',status:'completed',id:'a',content:[output]};
  const user = {role:'user',content:'ok'};
  const accepted = [user,{...user,content:[]},{role:'developer',content:[text,image,file]},
    {type:'message',role:'user',status:'completed',content:[text]},
    {role:'system',content:'literal {{raw}}',phase:null},
    {role:'assistant',content:[{...image,image_url:null,file_id:'file_2'}]},
    {...assistant,content:[file]},{...assistant,phase:'commentary'}];
  const rejected = [{...user,content:null},{...user,phase:'commentary'},{...user,id:null},
    {...user,status:null},{...user,type:null},{...user,type:'not_message'},{...user,other:'ignored'},
    {role:'system'},{role:'tool',content:'not a result'},
    {type:'message',id:'a',role:'user',content:'hello'},
    {type:'message',id:'a',role:'user',status:'completed',content:[{type:'input_image',file_id:'file_A'}]},
    {...assistant,content:[output,text]},{...assistant,id:''},
    {...assistant,content:[{...output,annotations:[{...ref,index:2}]}]}];
  for (const part of [{...text,extra:false},{...text,prompt_cache_breakpoint:null},
    {...image,file_id:'file_1'},{...image,image_url:null},{...file,file_id:null},{...file,file_data:'YQ=='},output]) {
    rejected.push({...user,content:[part]});
  }
  const client = new Proxy({}, {get() { assert.fail('unexpected SDK access'); }});
  for (const input of [null,user,[null],[{}],[assistant,assistant],[{...assistant,id:'bad id'}],Array(4097).fill(user)]) {
    assert.throws(() => readResponseResource(reply,{request:{...request,input}}),ResponseStreamProtocolError);
  }
  const prompt = {id:'p',version:'1'};
  const promptVersion = {...prompt,object:'prompt.version',definition:{request:{input:'prefix'},variables:{}}};
  assert.ok(readResponseResource({...reply,prompt},{request:{...request,input:null,prompt},promptVersion}));
  for (const row of accepted) {
    request.input = [row];
    const original = structuredClone(request);
    assert.equal(readResponseResource(reply,{request}),reply);
    assert.deepEqual(request,original);
  }
  for (const row of rejected) {
    request.input = [row];
    const original = structuredClone(request);
    assert.throws(() => readResponseResource(reply,{request}),ResponseStreamProtocolError,JSON.stringify(row));
    for (const method of [retrieveStoredResponse,cancelBackgroundResponse]) {
      await assert.rejects(method(client,request,{responseId:reply.id}),ResponseStreamProtocolError);
    }
    assert.deepEqual(request,original);
  }
  const reasoning = {type:'reasoning',id:'a',summary:[]};
  const seal = {type:'compaction',encrypted_content:'q4tc1:a:q4t1:opaque'};
  const distinct = {...seal,encrypted_content:'q4tc1:c:q4t1:opaque'};
  const valid = {...request,input:[assistant,{...reasoning,id:'b'},distinct]};
  assert.equal(readResponseResource(reply,{request:valid}),reply);
  promptVersion.definition.request.input = [assistant];
  for (const [input,opts] of [[[assistant,reasoning],{}],[[reasoning,assistant],{}],
    [[assistant,{id:'a'}],{}],[[assistant],{promptVersion}],[[assistant,seal],{}],
    [[seal,assistant],{}],[[seal],{promptVersion}]]) {
    const original = {...request,input,...(opts.promptVersion ? {prompt} : {})};
    assert.throws(() => readResponseResource({...reply,prompt:original.prompt},{request:original,...opts}),/message/);
    await assert.rejects(retrieveStoredResponse(client,original,{responseId:reply.id,...opts}),/message/);
  }
});

test('submitted message selector', async () => {
  const child = {type:'message',id:'child',role:'assistant',agent:{agent_name:'root/reader'},
    status:'completed',content:[{type:'output_text',text:'794',annotations:[]}]};
  const request = {background:true,stream:true,input:[child]}, responseId = 'resp_docs';
  const cursor = new ResponseStreamCursor(responseId);
  for (const [method,opts] of [[retrieveStoredResponse,{responseId}],[recoverStoredResponse,lookup],
    [resumeStoredResponse,{cursor}],[cancelBackgroundResponse,{responseId}]]) {
    const sent = [];
    const send = (...args) => { sent.push(args.at(-1)); throw Error('reached SDK'); };
    const client = {responses:{retrieve:send,create:send,cancel:send}};
    for (const beta of [false,true]) {
      await assert.rejects(method(client,request,{...opts,beta}),/selector/);
    }
    assert.equal(sent.length,0);
    await assert.rejects(method(client,request,{...opts,multiAgent:true}),/reached SDK/);
    assert.equal(sent.length,1);
    assert.equal(sent[0].headers['OpenAI-Beta'],'responses_multi_agent=v1');
  }
  assert.equal(cursor.sequence_number,null);
});

test('submitted message tool and resume', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const row = {role:'user',content:'{{literal}}'};
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true,input:[row]};
  const settings = {...replayGeneration(),tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const options = {request,promptVersion};
  assert.deepEqual(responseClientCalls(reply,options),reply.output);
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0,3),{...options,cursor}),/before a terminal/);
  const auth = {key:Buffer.alloc(32,1),scope:'submission'};
  const token = cursor.checkpoint(auth);
  row.content = null;
  assert.throws(() => responseClientCalls(reply,options),ResponseStreamProtocolError);
  const client = new Proxy({}, {get() { assert.fail('unexpected SDK access'); }});
  await assert.rejects(resumeStoredResponse(client,request,{cursor,promptVersion}),ResponseStreamProtocolError);
  assert.equal(cursor.checkpoint(auth),token);
  row.content = '{{literal}}';
  assert.equal(await readResponseTerminal(frames.slice(3),{...options,cursor}),reply);
});

test('registered generation definition bytes', async () => {
  const ref = {id:'p',version:'1'};
  const request = {input:'go',prompt:ref,background:true,tools:[],instructions:'short'};
  const reply = {id:'resp_docs',object:'response',status:'completed',background:true,
    prompt:ref,tools:[],temperature:0.25,instructions:'short',output:[]};
  for (const original of [{},{tools:[]},{tools:[{type:'function',name:'title'}]}]) {
    const settings = {...original,temperature:0.25,instructions:'读原件\n"标题"\\\u001f'};
    const definition = {variables:{},request:settings};
    const promptVersion = {...ref,object:'prompt.version',definition};
    settings.instructions += 'a'.repeat(256 * 1024 - Buffer.byteLength(JSON.stringify(definition)));
    const read = () => readResponseResource(reply,{request,promptVersion});
    assert.equal(read(),reply);
    settings.instructions += '!';
    const saved = settings.instructions;
    assert.throws(read,/prompt definition/);
    const client = new Proxy({}, {get() { assert.fail('unexpected SDK access'); }});
    for (const check of [retrieveStoredResponse,cancelBackgroundResponse]) {
      await assert.rejects(check(client,request,{responseId:reply.id,promptVersion}),/prompt definition/);
    }
    assert.equal(settings.instructions,saved);
  }

  // Check the untouched definition before and after freezing the SDK evidence.
  const frames = promptFrames(), saved = frames.at(-1).response;
  const body = {prompt:{id:saved.prompt.id},tools:saved.tools,tool_choice:'required',
    background:true,stream:true,instructions:null};
  const settings = {...replayGeneration(), instructions:''};
  const definition = {variables:{},request:settings};
  settings.instructions = 'a'.repeat(262144 - Buffer.byteLength(JSON.stringify(definition)));
  const promptVersion = {...saved.prompt,object:'prompt.version',definition};
  const options = {responseId:saved.id,promptVersion};
  const client = {responses:{retrieve:async () => saved,cancel:async () => saved}};
  for (const check of [retrieveStoredResponse,cancelBackgroundResponse]) {
    assert.equal(await check(client,body,options),saved);
  }
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0,3),{request:body,cursor,promptVersion}),/before a terminal/);
  const reads = [];
  client.responses.retrieve = async (_,query) => {
    reads.push(query.starting_after);
    return frames.slice(3);
  };
  settings.instructions += '!';
  await assert.rejects(resumeStoredResponse(client,body,{cursor,promptVersion}),/prompt definition/);
  assert.deepEqual(reads,[]);
  settings.instructions = settings.instructions.slice(0,-1);
  assert.equal(await resumeStoredResponse(client,body,{cursor,promptVersion}),saved);
  assert.deepEqual(reads,[frames[2].sequence_number]);
});

test('registered generation overridden instruction budget', async () => {
  const reply = promptFrames().at(-1).response;
  const variables = {x:'a'.repeat(32769)};
  reply.prompt.variables = variables;
  const request = {prompt:{id:reply.prompt.id,variables},input:'keep',background:true};
  const settings = {...replayGeneration(),tools:reply.tools,instructions:'{{x}}'.repeat(512)};
  const promptVersion = {id:reply.prompt.id,version:reply.prompt.version,object:'prompt.version',
    definition:{variables:{x:'string'},request:settings}};
  for (const instructions of ['short',null]) {
    reply.instructions = instructions;
    assert.equal(readResponseResource(reply,{request:{...request,instructions},promptVersion}),reply);
  }
  const client = {responses:{cancel:() => assert.fail('no transport')}};
  const options = {responseId:reply.id,promptVersion};
  await assert.rejects(cancelBackgroundResponse(client,request,options),ResponseStreamProtocolError);
  for (const [count,value] of [[1025,''],[1024,'b'.repeat(192 << 10)]]) {
    settings.instructions = '{{x}}'.repeat(count);
    variables.x = value;
    await assert.rejects(cancelBackgroundResponse(client,{...request,instructions:null},options),
      ResponseStreamProtocolError);
  }
});

test('registered generation explicit invalid before cancel', async () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id,variables:{x:'ok'}},background:true};
  const settings = {...replayGeneration(),tools:reply.tools,instructions:'{{x}}'};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{x:'string'},request:settings}};
  let sent = 0;
  const client = {responses:{cancel:() => {sent++; return reply;}}};
  for (const change of [{model:'bad model'},{reasoning:{other:true}},{instructions:'a'.repeat((16 << 20)+1)},
    {prompt:{...request.prompt,variables:{x:'ok',extra:'v'}}},
    {prompt:{...request.prompt,variables:{}},instructions:'short'}]) {
    await assert.rejects(cancelBackgroundResponse(client,{...request,...change},{responseId:reply.id,promptVersion}),
      ResponseStreamProtocolError);
  }
  assert.equal(sent,0);
});

test('registered generation cancel freezes template', async () => {
  // The job may finish before cancellation arrives.
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const settings = {...replayGeneration(),tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  let sent = 0;
  const client = {responses:{cancel:async id => {
    assert.equal(id,reply.id);
    sent++;
    settings.reasoning.effort = 'high';
    return reply;
  }}};
  for (const invalid of [{temperature:true},{model:'bad model'},{max_output_tokens:0},
    {reasoning:{mode:null}},{reasoning:{other:true}},{instructions:'{{missing}}'},{instructions:'{{unknown'}]) {
    const damaged = structuredClone(promptVersion);
    Object.assign(damaged.definition.request,invalid);
    await assert.rejects(cancelBackgroundResponse(client,request,{responseId:reply.id,promptVersion:damaged}),
      ResponseStreamProtocolError);
  }
  assert.equal(sent,0);
  assert.equal(await cancelBackgroundResponse(client,request,{responseId:reply.id,promptVersion}),reply);
  assert.equal(sent,1);
  await assert.rejects(cancelBackgroundResponse(client,request,{responseId:reply.id,promptVersion}),
    ResponseStreamProtocolError);
  assert.equal(sent,2);
});

test('registered text format binds before the first echo', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const format = {type:'json_schema',name:'read_title',schema:{type:'object'},strict:true};
  for (const event of frames) if (event.response) {
    event.response.text = {format:structuredClone(format),verbosity:'medium'};
  }
  const settings = {...replayGeneration(),text:{format},tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0,3),{request,cursor,promptVersion}),/before a terminal/);
  const auth = {key:Buffer.alloc(32,1),scope:'test'};
  const token = cursor.checkpoint(auth);
  assert.ok(!token.includes('read_title'));
  for (const change of [{format:{...format,name:'other'}},{format,verbosity:'high'},
    {format:{...format,schema:{type:'object',required:['x']}}},{}]) {
    const other = structuredClone(promptVersion);
    other.definition.request.text = change;
    const restored = ResponseStreamCursor.fromCheckpoint(token,{responseId:reply.id,...auth});
    await assert.rejects(readResponseTerminal(frames.slice(3),
      {request,cursor:restored,promptVersion:other}),ResponseStreamProtocolError);
    assert.equal(restored.checkpoint(auth),token);
  }
  await assert.rejects(readResponseTerminal(frames.slice(3),
    {request:{...request,text:settings.text},cursor,promptVersion}),ResponseStreamProtocolError);
  assert.equal(await readResponseTerminal(frames.slice(3),{request,cursor,promptVersion}),reply);
  assert.equal(Object.hasOwn(request,'text'),false);
});

test('registered text replaces inactive schema', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const format = {type:'json_schema',name:'unused',schema:{$ref:'#/missing'}};
  const settings = {...replayGeneration(),text:{format},tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  for (const [text,type] of [[{format:{type:'json_object'}},'json_object'],[{verbosity:'high'},'text']]) {
    for (const event of frames) if (event.response) {
      event.response.text = {format:{type},verbosity:text.verbosity ?? 'medium'};
    }
    assert.equal(await readResponseTerminal(frames,{request:{...request,text},promptVersion}),reply);
  }
  const client = {withOptions:() => assert.fail('no transport')};
  for (const read of [retrieveStoredResponse,cancelBackgroundResponse]) {
    const options = {responseId:reply.id,promptVersion};
    for (const text of [false,[],'text']) {
      await assert.rejects(read(client,{...request,text},options),ResponseStreamProtocolError);
    }
    format.schema = [];
    await assert.rejects(read(client,{...request,text:{}},options),ResponseStreamProtocolError);
    format.schema = {$ref:'#/missing'};
  }
});

test('registered text invalid before I/O', async () => {
  const request = {prompt:{id:'pmpt_test'},background:true};
  const client = {withOptions:() => assert.fail('no transport')};
  for (const text of [null,false,{format:null},{unexpected:true},{verbosity:'invalid'},
    {format:{type:'json_object',strict:true}},
    {format:{type:'json_schema',name:'n',schema:{},description:null}},
    {format:{type:'json_schema',name:'n',schema:{$ref:'#/missing'}}}]) {
    const promptVersion = {id:'pmpt_test',object:'prompt.version',version:'1',
      definition:{variables:{},request:{...replayGeneration(),text}}};
    for (const read of [retrieveStoredResponse,cancelBackgroundResponse]) {
      await assert.rejects(read(client,request,{responseId:'resp_original',promptVersion}),ResponseStreamProtocolError);
    }
  }
});

test('registered original result precedes direct submission', () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const call = {type:'function_call',name:'old',arguments:'{}',call_id:'prior'};
  const parts = [{type:'input_image',file_id:'file_x'}];
  const result = {type:'function_call_output',id:'past',output:parts,call_id:null};
  const settings = {...replayGeneration(),input:[call,result],tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const item = {...result,call_id:'prior',status:'completed'};
  const key = reply.output[0].call_id, results = new Map([[key,'answer']]);
  const submissionTargets = {call_ids:[key]};
  const options = {request,responseId:reply.id,promptVersion,toolHistory:{referenced_items:[item]},submissionTargets};
  const answer = {type:'function_call_output',output:'answer'};
  const body = {previous_response_id:reply.id,input:[answer]};
  for (const payload of ['prior answer',parts]) {
    result.output = item.output = payload;
    for (const row of [result,{id:'past'}]) {
      settings.input = [call,row];
      assert.deepEqual(verifiedResponseToolSubmission(reply,results,body,options),body);
      submissionTargets.resolved_items = [{...answer,id:'past',call_id:key,status:'completed'}];
      assert.throws(() => verifiedResponseToolSubmission(reply,results,body,options),ResponseStreamProtocolError);
      delete submissionTargets.resolved_items;
    }
  }
  assert.equal(result.call_id,null);
  assert.equal(Object.hasOwn(answer,'call_id'),false);
});

test('registered original result is bound before I/O and resume', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const call = {type:'function_call',name:'old',arguments:'{}',call_id:'prior'};
  const result = {type:'function_call_output',id:'saved',output:'done',status:null,name:null};
  const settings = {...replayGeneration(),input:[call,result],tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const item = {type:'function_call_output',id:'saved',call_id:'prior',output:'done',status:'completed'};
  const client = {withOptions:() => assert.fail('no transport')};
  for (const referenced_items of [[],[{...item,status:'incomplete'}],[{...item,call_id:'wrong'}],
    [{...item,output:'other'}],[{...item,caller:{type:'direct'}}]]) {
    for (const read of [retrieveStoredResponse,cancelBackgroundResponse]) {
      await assert.rejects(read(client,request,{responseId:'resp_original',promptVersion,
        toolHistory:{referenced_items}}),ResponseStreamProtocolError);
    }
  }
  for (const source of [result,{...result,call_id:null}]) {
    settings.input = [call,source];
    const cursor = new ResponseStreamCursor();
    const options = {request,cursor,promptVersion,toolHistory:{referenced_items:[item]}};
    await assert.rejects(readResponseTerminal(frames.slice(0,3),options),/before a terminal/);
    assert.ok(source.call_id == null);
    for (const modified of [{...item,call_id:'other'},{...item,output:'different'}]) {
      await assert.rejects(readResponseTerminal(frames.slice(3),
        {...options,toolHistory:{referenced_items:[modified]}}),ResponseStreamProtocolError);
      assert.equal(cursor.sequence_number,2);
    }
    assert.equal(await readResponseTerminal(frames.slice(3),options),reply);
  }
  assert.equal(Object.hasOwn(result,'call_id'),false);
});

test('registered reference cursor pins literal and identity', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const settings = {...replayGeneration(),input:[{id:'m'}],tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const item = {id:'m',type:'message',status:'completed',role:'user',content:[{type:'input_text',text:'{{ literal }}'}]};
  const cursor = new ResponseStreamCursor();
  const options = {request,cursor,promptVersion,toolHistory:{referenced_items:[item]}};
  await assert.rejects(readResponseTerminal(frames.slice(0,3),options),/before a terminal/);
  for (const modified of [{...item,id:'x'},{...item,content:[{type:'input_text',text:'other'}]}]) {
    await assert.rejects(readResponseTerminal(frames.slice(3),
      {...options,toolHistory:{referenced_items:[modified]}}),/changed/);
    assert.equal(cursor.sequence_number,2);
  }
  assert.equal(await readResponseTerminal(frames.slice(3),options),reply);
});

test('registered results reserve both identifiers', () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const call = {type:'custom_tool_call',name:'old',input:'{{ literal }}',id:'past',call_id:'settled'};
  const result = {type:'custom_tool_call_output',call_id:'settled',output:'done'};
  const settings = {...replayGeneration(),input:[call,result],tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  assert.deepEqual(responseClientCalls(reply,{request,promptVersion}),reply.output);
  for (const key of ['id','call_id']) {
    const output = [{...reply.output[0],[key]:call[key]}];
    assert.throws(() => responseClientCalls({...reply,output},{request,promptVersion}),ResponseStreamProtocolError);
  }
  assert.equal(Object.hasOwn(result,'status'),false);
});

test('registered search and client calls share identifiers', () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const settings = {...replayGeneration(),tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const search = [{type:'tool_search_call',call_id:'settled',arguments:{}},
    {type:'tool_search_output',call_id:'settled',tools:[]}];
  for (const payload of [{type:'function_call',arguments:'{}'},{type:'custom_tool_call',input:'literal'}]) {
    const call = {...payload,name:'old',call_id:'settled'};
    const result = {type:call.type+'_output',call_id:'settled',output:'done'};
    for (const items of [[call,result,...search],[...search,call,result],
      [call,{role:'developer',content:'more'},result]]) {
      settings.input = items;
      assert.throws(() => responseClientCalls(reply,{request,promptVersion}),ResponseStreamProtocolError);
    }
    const server = search.map(row => ({...row,call_id:null,execution:'server'}));
    settings.input = [...server,call,{role:'user',content:'wait'},result];
    assert.deepEqual(responseClientCalls(reply,{request,promptVersion}),reply.output);
  }
});

test('changed registered result target stops before resume', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const call = {type:'function_call',name:'old',call_id:'stored',arguments:'rejected text'};
  const result = {type:'function_call_output',name:'old',output:'rejected'};
  const settings = {...replayGeneration(),input:[call,result],tools:reply.tools};
  const promptVersion = {...reply.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0,3),{cursor,request,promptVersion}),/before a terminal/);
  for (const change of [{call_id:'stored'},{output:'other'}]) {
    const changed = structuredClone(promptVersion);
    Object.assign(changed.definition.request.input[1],change);
    const client = {responses:{retrieve:() => assert.fail('unexpected lookup')}};
    await assert.rejects(resumeStoredResponse(client,request,{cursor,promptVersion:changed}),/changed/);
    assert.equal(cursor.sequence_number,2);
  }
  assert.equal(Object.hasOwn(result,'call_id'),false);
  assert.equal(await readResponseTerminal(frames.slice(3),{cursor,request,promptVersion}),reply);
});

test('changed registered search query stops before resume', async () => {
  const frames = promptFrames(), saved = frames.at(-1).response;
  const request = {prompt:{id:saved.prompt.id},stream:true,background:true};
  const query = {type:'tool_search_call',execution:'server',arguments:{paths:['project']}};
  const found = {type:'tool_search_output',execution:'server',tools:[]};
  const settings = {...replayGeneration(),input:[query,found],tools:saved.tools};
  const promptVersion = {...saved.prompt,object:'prompt.version',definition:{variables:{},request:settings}};
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0,3),{cursor,request,promptVersion}),/before a terminal/);
  const changed = structuredClone(promptVersion);
  changed.definition.request.input[0].arguments.paths[0] = 'different';
  const client = {responses:{retrieve:() => assert.fail('unexpected lookup')}};
  await assert.rejects(resumeStoredResponse(client,request,{cursor,promptVersion:changed}),/changed/);
  assert.equal(cursor.sequence_number,2);
  assert.equal(await readResponseTerminal(frames.slice(3),{cursor,request,promptVersion}),saved);
});

test('changed registered declarations stop a saved read before transport', async () => {
  const frames = promptFrames(), saved = frames.at(-1).response;
  const request = {prompt:{id:saved.prompt.id},stream:true,background:true};
  const tools = structuredClone(saved.tools);
  const promptVersion = {...saved.prompt,object:'prompt.version',definition:{variables:{},request:{...replayGeneration(),tools}}};
  assert.deepEqual(responseClientCalls(saved,{request:{...request,tools:undefined},promptVersion}),saved.output);
  let cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0,3),{cursor,request,promptVersion}),/before a terminal/);
  const auth = {scope:'fixture',key:Buffer.alloc(32)};
  const token = cursor.checkpoint(auth);
  assert.ok(!token.includes('read_project_record'));
  cursor = ResponseStreamCursor.fromCheckpoint(token,{...auth,responseId:saved.id});
  const client = {responses:{retrieve:() => assert.fail('unexpected lookup')}};
  for (const settings of [{},{tools:[]},{tools:[{type:'custom',name:tools[0].name}]},
    {input:[{type:'additional_tools',role:'developer',tools}]}]) {
    const changed = {...promptVersion,definition:{variables:{},request:{...replayGeneration(),...settings}}};
    await assert.rejects(resumeStoredResponse(client,request,{cursor,promptVersion:changed}),/changed/);
    assert.equal(cursor.checkpoint(auth),token);
  }
  assert.throws(() => responseClientCalls(saved,{request,
    promptVersion:{...promptVersion,definition:{variables:{},request:replayGeneration()}}}),ResponseStreamProtocolError);
  assert.equal(await readResponseTerminal(frames.slice(3),{cursor,request,promptVersion}),saved);
});

test('prompt echo cannot relax local tool controls', () => {
  const reply = promptFrames().at(-1).response;
  const request = {prompt:{id:reply.prompt.id},stream:true,background:true};
  const saved = {...reply,tool_choice:'auto',parallel_tool_calls:true,max_tool_calls:null};
  const limits = {tool_choice:'none',parallel_tool_calls:false,max_tool_calls:1};
  for (const [key,value] of Object.entries(limits)) {
    for (const settings of [{[key]:value},{[key]:value,tools:reply.tools}]) {
      const promptVersion = {...reply.prompt,object:'prompt.version',definition:{request:settings}};
      assert.throws(() => responseClientCalls(saved,{request,promptVersion}),/differ/);
      const posted = {...request,[key]:saved[key]};
      assert.deepEqual(responseClientCalls(saved,{request:posted,promptVersion}),reply.output);
    }
  }
});

test('registered prompt scores bind both tool delivery and results', async () => {
  const frames = promptFrames();
  for (const event of frames) if (event.response) event.response.top_logprobs = 1;
  const saved = frames.at(-1).response, ref = saved.prompt, responseId = saved.id;
  const promptVersion = {...ref,object:'prompt.version',definition:{request:{top_logprobs:1}}};
  const request = {prompt:{id:ref.id},stream:true,background:true,top_logprobs:undefined};
  const options = {request, responseId, promptVersion};
  assert.deepEqual(responseClientCalls(saved, options),saved.output);
  const results = new Map([[saved.output[0].call_id,'ok']]);
  assert.throws(() => responseToolOutputs(saved,results,options), /Missing original tool declaration/);
  const input = [{type:'additional_tools',role:'developer',tools:structuredClone(frames[0].response.tools)}];
  const declared = {...options,request:{...request,input}};
  assert.equal(responseToolOutputs(saved, results, declared)[0].output,'ok');
  for (const value of [null,0]) {
    const explicit = {...options,request:{...request,top_logprobs:value}};
    assert.throws(() => responseClientCalls(saved,explicit), /top_logprobs/);
    responseClientCalls({...saved,top_logprobs:0},explicit);
  }
  assert.throws(() => responseClientCalls(saved,{request}), /top_logprobs/);
  for (const change of [{prompt:{...ref,version:'2'}},{prompt:null},{top_logprobs:true},{top_logprobs:2}]) {
    assert.throws(() => responseClientCalls({...saved,...change}, options), /prompt|top_logprobs/);
  }
  const client = {responses:{retrieve:() => assert.fail('unexpected lookup')}};
  for (const change of [{version:'2'}, {id:'prompt_other'}, {object:'prompt'}, {version:1},
      {definition:{api:'realtime',request:{}}}, {definition:{request:{top_logprobs:21}}}]) {
    await assert.rejects(retrieveStoredResponse(client,{...request,prompt:ref},{
      responseId,promptVersion:{...promptVersion,...change}}), /prompt|top_logprobs/);
  }
});

test('signed prompt cursor binds the effective score settings before GET', async () => {
  const frames = promptFrames();
  for (const event of frames) if (event.response) event.response.top_logprobs = 1;
  const saved = frames.at(-1).response, responseId = saved.id;
  const request = {prompt:{id:saved.prompt.id}, stream:true, background:true};
  const promptVersion = {...saved.prompt, object:'prompt.version',
    definition:{request:{top_logprobs:1,input:'private-template'}}};
  let cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0,3),{cursor,request,promptVersion}), /before a terminal/);
  const auth = {scope:'fixture',key:Buffer.alloc(32)};
  const token = cursor.checkpoint(auth);
  assert.ok(!token.includes('private-template'));
  cursor = ResponseStreamCursor.fromCheckpoint(token,{...auth,responseId});
  const client = {responses:{retrieve:() => assert.fail('unexpected lookup')}};
  for (const changed of [null,{...promptVersion,version:'2'},{...promptVersion,definition:{request:{}}},
      {...promptVersion,definition:{request:{top_logprobs:1,include:['message.output_text.logprobs']}}}]) {
    await assert.rejects(resumeStoredResponse(client,request,{cursor,promptVersion:changed}), /changed|prompt/);
    assert.equal(cursor.sequence_number,2);
  }
  assert.equal(await readResponseTerminal(frames.slice(3), {cursor,request,promptVersion}),saved);
  const terminal = {...frames.at(-1),sequence_number:0,response:{...saved,top_logprobs:0}};
  cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal([terminal],{cursor,request,promptVersion}),/top_logprobs/);
  assert.equal(cursor.response_id,null);
});

test('registered prompt score visibility uses the effective include and GET projection', () => {
  const {request,response} = probabilityFixture();
  const {include} = request;
  request.include = undefined;
  request.prompt = {id:'prompt_score'};
  response.prompt = {...request.prompt,version:'1'};
  response.top_logprobs = 0;
  const promptVersion = {...response.prompt,object:'prompt.version',definition:{request:{include}}};
  const opts = {request,promptVersion};
  readResponseResource(response,opts);
  readResponseResource(response,{...opts,retrievalInclude:include});
  assert.throws(() => readResponseResource(response,{...opts,retrievalInclude:[]}),/logprobs/);
  for (const value of [[],null]) {
    assert.throws(() => readResponseResource(response,{...opts,request:{...request,include:value}}),/logprobs/);
  }
  response.output[1].content[0].logprobs = [];
  readResponseResource(response,{...opts,retrievalInclude:[]});
  assert.throws(() => readResponseResource(response,opts),/Logprobs do not match visible content/);
});

test('legacy queue pins old effort only for the original response', async () => {
  const frames = promptFrames();
  for (const event of frames) if (event.response) {
    event.response.prompt = null;
    event.response.reasoning.effort = 'xhigh';
  }
  const first = frames[0].response, saved = frames.at(-1).response;
  const body = {input:'Q', stream:true, background:true, temperature:0,
    tools:first.tools, tool_choice:'required', parallel_tool_calls:false};
  const opts = {responseId:first.id, legacyQueue:structuredClone(first)};
  for (const patch of [{}, {reasoning:null}, {reasoning:{effort:null}}]) {
    const request = {...body,...patch};
    assert.throws(() => responseClientCalls(saved,{request}), /reasoning.effort/);
    assert.deepEqual(responseClientCalls(saved,{request,...opts}),saved.output);
    const results = new Map([[saved.output[0].call_id,'ok']]);
    assert.equal(responseToolOutputs(saved, results, {request,...opts})[0].output,'ok');
    assert.equal(await readResponseTerminal(frames,{request,...opts}), saved);
  }
  for (const change of [{created_at:first.created_at+1}, {max_output_tokens:3},
      {model:'other'}, {reasoning:{...saved.reasoning,effort:'medium'}}]) {
    assert.throws(() => readResponseResource({...saved,...change},{request:body,...opts}), ResponseStreamProtocolError);
  }
  const client = {responses:{retrieve:() => assert.fail('unexpected lookup')}};
  for (const change of [{id:'resp_other'}, {status:'in_progress'}, {background:false},
      {previous_response_id:'resp_other'}, {conversation:{id:'conv_other'}},
      {metadata:{wrong:'owner'}}, {reasoning:{effort:'medium'}}]) {
    await assert.rejects(retrieveStoredResponse(client,body,{
      responseId:first.id,legacyQueue:{...first,...change}}), /legacy queued|metadata|context/);
  }
  for (const change of [{background:false}, {reasoning:{effort:'medium'}}, {max_output_tokens:1}]) {
    await assert.rejects(retrieveStoredResponse(client,{...body,...change},opts), /legacy queued/);
  }
});

test('legacy queue pins prompt version and operation without a model', async () => {
  const frames = promptFrames();
  for (const event of frames) if (event.response) event.response.reasoning.effort = 'xhigh';
  const first = frames[0].response, saved = frames.at(-1).response, prompt = first.prompt;
  const opts = {responseId:first.id, legacyQueue:structuredClone(first)};
  const request = {prompt:{id:prompt.id}, stream:true, background:true, reasoning:null};
  for (const reasoning of [null, {}, {effort:null}]) {
    const body = {...request, reasoning};
    assert.deepEqual(responseClientCalls(saved, {request:body,...opts}),saved.output);
    assert.equal(await readResponseTerminal(frames,{request:body,...opts}),saved);
    assert.throws(() => responseClientCalls(saved,{request:{...body, model:saved.model}}), /reasoning.effort/);
  }
  for (const change of [{prompt:{...prompt,version:'2'}},{prompt:null},{store:false},{metadata:{wrong:'owner'}}]) {
    assert.throws(() => responseClientCalls({...saved,...change}, {request,...opts}), /prompt|metadata|flag/);
  }
  for (const ref of [{...prompt,version:'2'},{id:'prompt_other'}]) {
    assert.throws(() => responseClientCalls(saved,{request:{...request,prompt:ref},...opts}), /prompt/);
  }
  assert.throws(() => responseClientCalls(saved,{request:{...request,prompt:null},...opts}), /legacy queued/);
});

test('check sampling before acknowledging a snapshot', async () => {
  const frames = promptFrames();
  const cursor = new ResponseStreamCursor();
  const request = {prompt: frames[0].response.prompt, temperature: 2};
  frames[0].response.temperature = 2;
  delete frames[1].response.temperature;
  await assert.rejects(readResponseTerminal(frames, {cursor, request}), /settings/);
  assert.equal(cursor.sequence_number, 0);
});

test('freeze explicit settings before consuming events', async () => {
  const frames = promptFrames();
  const request = {prompt: frames.at(-1).response.prompt, reasoning: {effort: 'none'}};
  const cursor = new ResponseStreamCursor();
  async function* source() {
    request.reasoning.effort = 'high';
    yield frames[0];
    frames[1].response.reasoning.effort = 'high';
    yield frames[1];
    assert.fail('Read beyond the mismatched snapshot');
  }
  await assert.rejects(readResponseTerminal(source(), {request, cursor}), /reasoning/);
  assert.equal(cursor.sequence_number, 0);
});

test('tool dispatch requires the original prompt and selected version', () => {
  const resource = promptFrames().at(-1).response;
  const request = { prompt: resource.prompt };
  assert.deepEqual(responseClientCalls(resource, { request }).map(c => c.name), ['read_project_record']);
  for (const change of [{ id: 'other' }, { version: '2' }, { version: '1\n' }, { version: null },
    { variables: { x: 'changed' } }, { unknown: true }]) {
    assert.throws(() => responseClientCalls({ ...resource, prompt: { ...resource.prompt, ...change } },
      { request }), ResponseStreamProtocolError);
  }
  for (const prompt of [null, undefined]) {
    assert.throws(() => responseClientCalls({ ...resource, prompt }, { request }), ResponseStreamProtocolError);
  }
  for (const other of [{ input: 'question' }, { prompt: null }]) {
    assert.throws(() => responseClientCalls(resource, { request: other }), ResponseStreamProtocolError);
  }
});

const auth = { key: Uint8Array.from({ length: 32 }, (_, i) => i), scope: '团队/a' };
const signedVector = 'q4t_rc1.0.0.created.u.-.-.-.' +
  '44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a.' +
  '12531ed02c3b384720355cab7e69b83f0a1fa750f4b6ee9042b99efc85934470';
function restoreCursor(token, options = {}) {
  return ResponseStreamCursor.fromCheckpoint(token, { ...auth, responseId: 'resp_a', ...options });
}
async function checkpointPrefix(events = [], request) {
  const cursor = new ResponseStreamCursor();
  const start = { type: 'response.created', response: { id: 'resp_a' }, sequence_number: 0 };
  await assert.rejects(readResponseTerminal([start, ...events], { request, cursor }), /before a terminal/);
  return cursor;
}

test('checkpoints distinguish presence for each create field', async () => {
  const schema = new URL('../../docs/serve-application-v1.schema.json', import.meta.url);
  const defs = JSON.parse(readFileSync(schema, 'utf8')).$defs;
  const create = defs.agent_history_response_create;
  const shape = create.$ref ? defs[create.$ref.split('/').at(-1)] : create;
  const fields = Object.keys(shape.properties).filter(key => key !== 'q4t_replay_only');
  assert.ok(['seed', 'context_management', 'multi_agent'].every(key => fields.includes(key)));
  const token = (await checkpointPrefix()).checkpoint(auth);
  for (const field of fields) {
    await assert.rejects(readResponseTerminal([], { cursor: restoreCursor(token),
      request: { [field]: null } }), /changed/, field);
  }
});

test('resume binds submitted input and settings before a standard or beta GET', async () => {
  const request = { stream: true, input: 'private question', temperature: 0, top_p: 1,
    instructions: 'private instruction', reasoning: { effort: 'none' }, max_output_tokens: 512,
    truncation: 'disabled', store: true, background: true, metadata: { task: 'A' },
    stream_options: { include_obfuscation: false } };
  const cursor = await checkpointPrefix([], request);
  const token = cursor.checkpoint(auth);
  assert.ok(!token.includes('private'));
  const responses = { retrieve: () => assert.fail('unexpected GET') };
  const client = { responses, beta: { responses } };
  for (const key of Object.keys(request).filter(key => key !== 'stream')) {
    const missing = { ...request };
    delete missing[key];
    for (const changed of [missing, { ...request, [key]: null }]) {
      const saved = restoreCursor(token);
      await assert.rejects(resumeStoredResponse(client, changed, { cursor }), /changed/);
      await assert.rejects(resumeStoredResponse(client, changed, { cursor: saved, beta: true }), /changed/);
      assert.equal(saved.checkpoint(auth), token);
      assert.equal(cursor.checkpoint(auth), token);
    }
  }
});

test('resume binds media and local references before iteration', async () => {
  const message = { type: 'message', id: 'msg_1', role: 'user', status: 'completed',
    content: [{ type: 'input_image', detail: 'auto', file_id: 'file_A' }] };
  for (const referenced of [false, true]) {
    const input = [referenced ? { type: 'item_reference', id: 'msg_1' } : message];
    const toolHistory = referenced ? { referenced_items: [message] } : undefined;
    const options = { request: { input, stream: true }, toolHistory };
    const cursor = new ResponseStreamCursor();
    const event = { type: 'response.created', response: { id: 'resp_a' }, sequence_number: 0 };
    await assert.rejects(readResponseTerminal([event], { cursor, ...options }), /before a terminal/);
    const token = cursor.checkpoint(auth);
    message.content[0].file_id = 'file_B';
    await assert.rejects(readResponseTerminal(null, { ...options, cursor: restoreCursor(token) }), /changed/);
    message.content[0].file_id = 'file_A';
    await assert.rejects(readResponseTerminal([], { ...options, cursor: restoreCursor(token) }), /before a terminal/);
  }
});

test('progress-only checkpoints require the same output events as continuous streams', async () => {
  const call = callFixture();
  Object.assign(call.request, { stream: true, text: { format: { type: 'json_object' } } });
  for (const { events, request } of [call, messageFixture(), spoken()]) {
    const responseId = events[0].response.id;
    for (const phase of ['created', 'queued', 'in_progress']) {
      const prefix = [events[0]];
      if (phase !== 'created') prefix.push({
        type: 'response.' + phase, response: { id: responseId }, sequence_number: 1,
      });
      const original = new ResponseStreamCursor();
      const opening = { ...events[1], sequence_number: prefix.length };
      await assert.rejects(readResponseTerminal([...prefix, opening], { request, cursor: original }),
        /before a terminal/);
      assert.equal(original.sequence_number, prefix.length - 1);
      const token = original.checkpoint(auth);
      for (const cursor of [original, restoreCursor(token, { responseId })]) {
        const sequence = (event, i) => ({ ...event, sequence_number: prefix.length + i });
        for (const tail of [events.slice(-1), events.slice(2)]) {
          const replay = tail.map(sequence);
          const options = { request, retrieveStored: () => assert.fail('unexpected GET') };
          await assert.rejects(readResponseTerminal([...prefix, ...replay], options), ResponseStreamProtocolError);
          await assert.rejects(readResponseTerminal(replay, { ...options, cursor }), ResponseStreamProtocolError);
          assert.equal(cursor.checkpoint(auth), token);
        }
        assert.equal(await readResponseTerminal(events.slice(1).map(sequence), { request, cursor }),
          events.at(-1).response);
        assert.equal(cursor.terminal, true);
      }
    }
  }
});

test('signed Python and Node vector requires verified origin and trusted bindings', async () => {
  const cursor = await checkpointPrefix();
  assert.equal(cursor.checkpoint(auth), signedVector);
  assert.equal(restoreCursor(signedVector).checkpoint(auth), signedVector);
  for (const fresh of [new ResponseStreamCursor(), new ResponseStreamCursor('resp_a', 0)]) {
    assert.throws(() => fresh.checkpoint(auth), TypeError);
  }
  for (const bad of [{ key: Buffer.alloc(31) }, { key: 'x'.repeat(32) }, { scope: '' }, { scope: 'x\0y' },
    { scope: '界'.repeat(171) }, { scope: '\udfff' }]) {
    assert.throws(() => cursor.checkpoint({ ...auth, ...bad }), TypeError);
  }
  for (const bad of [{ key: Buffer.alloc(32) }, { scope: '团队/b' }, { responseId: 'other' }]) {
    assert.throws(() => restoreCursor(signedVector, bad), ResponseStreamProtocolError);
  }
  for (const bad of [null, signedVector.slice(0, -1), signedVector + '\n', signedVector + '.x', 'x'.repeat(513), '错',
    signedVector.replace('.0.0.', '.8.1.'), signedVector.replace('created', 'terminal')]) {
    assert.throws(() => restoreCursor(bad), ResponseStreamProtocolError);
  }
});

test('authenticated but malformed checkpoint fields fail closed', () => {
  for (const [index, value] of ['v2', '01', 'yes', 'resumed', 'Z', '1', 'bad', 'loud', ''].entries()) {
    const fields = signedVector.split('.').slice(0, -1);
    fields[index] = value;
    const body = fields.join('.');
    const tag = createHmac('sha256', auth.key).update('q4t.responses.cursor.v1\0团队/a\0resp_a\0' + body).digest('hex');
    assert.throws(() => restoreCursor(body + '.' + tag), ResponseStreamProtocolError);
  }
});

test('unsequenced progress binds identity before a lookup or terminal', async () => {
  const entry = { id: 'resp_a', model: 'alpha', previous_response_id: null, conversation: null };
  const first = { type: 'response.created', response: entry };
  const final = { type: 'response.completed', response: { ...entry, status: 'completed' } };
  assert.equal(await readResponseTerminal([first, final]), final.response);
  for (const patch of [{ model: 'beta' }, { previous_response_id: 'resp_b' }, { conversation: { id: 'conv_other' } }]) {
    for (const type of ['response.in_progress', 'response.completed']) {
      const resource = type === 'response.in_progress' ? entry : final.response;
      const changed = { type, response: { ...resource, ...patch } };
      await assert.rejects(readResponseTerminal([first, changed], {
        retrieveStored: () => assert.fail('unexpected GET'),
      }), /response identity/);
    }
  }
});

test('a predecessor cannot establish a cursor even without an echo', async () => {
  const earlier = 'resp_prior';
  const request = {input:'check', previous_response_id:earlier, stream:true};
  for (const type of ['response.created', 'response.completed']) {
    for (const [original, echo] of [[request, {}], [request, {previous_response_id:earlier}],
      [undefined, {previous_response_id:earlier}]]) {
      const response = {id:earlier, ...echo};
      if (type === 'response.completed') response.status = 'completed';
      async function* source() {
        yield {type, sequence_number:0, response};
        assert.fail('the first contradiction should stop the reader');
      }
      for (const responseId of [undefined, earlier]) {
        const cursor = new ResponseStreamCursor();
        await assert.rejects(readResponseTerminal(source(), {cursor, request:original, responseId}),
          e => e instanceof ResponseStreamProtocolError && /previous response ID/.test(e.message) &&
            (responseId == null ? e.response_id == null : e.response_id === earlier));
        assert.equal(cursor.response_id, null);
        assert.equal(cursor.sequence_number, null);
      }
    }
  }
});

test('the first stream event cannot redirect to a different parent', async () => {
  for (const [key, correct, other] of [['previous_response_id', 'resp_A', 'resp_C'],
    ['conversation', {id:'conv_A'}, {id:'conv_C'}]]) {
    const request = {input:'check', stream:true, [key]:correct};
    for (const type of ['response.created', 'response.completed']) {
      for (const echo of [other, null, undefined]) {
        if (echo === undefined && type === 'response.created') continue; // Partial progress.
        const response = {id:'resp_B'};
        if (type === 'response.completed') response.status = 'completed';
        if (echo !== undefined) response[key] = echo;
        async function* interrupted() {
          yield {type, sequence_number:0, response};
          assert.fail('cannot wait for EOF to check the parent');
        }
        for (const responseId of [null, 'resp_B']) {
          const cursor = new ResponseStreamCursor();
          await assert.rejects(readResponseTerminal(interrupted(), {cursor, request, responseId}),
            e => e instanceof ResponseStreamProtocolError && /context differs/.test(e.message) &&
              e.response_id === responseId);
          assert.equal(cursor.response_id, null);
          assert.equal(cursor.sequence_number, null);
        }
      }
    }
  }
});

test('a conflicting snapshot preserves the original checkpoint', async () => {
  const request = {input:'read', stream:true, previous_response_id:'resp_parent'};
  const cursor = await checkpointPrefix([], request);
  const token = cursor.checkpoint(auth);
  for (const current of [cursor, restoreCursor(token)]) {
    const event = {type:'response.in_progress', sequence_number:1,
      response:{id:'resp_a', previous_response_id:'resp_a'}};
    await assert.rejects(readResponseTerminal([event], {cursor:current, request}),
      e => e instanceof ResponseStreamProtocolError && /previous response ID/.test(e.message) &&
        e.response_id === 'resp_a');
    assert.equal(current.checkpoint(auth), token);
    assert.equal(current.terminal, false);
  }
  const result = {id:'resp_a', object:'response', previous_response_id:'resp_a', status:'cancelled', output:[]};
  assert.throws(() => readResponseResource(result), /previous response ID/);
});

test('old checkpoints cannot resume an ID that was its own parent', async () => {
  // Issued by the previous Python reader for a response.created with id and
  // previous_response_id both set to resp_a and no request.
  const token = 'q4t_rc3.0.0.created.u.-.-.-.RBNvo1WzZ4oRRq0W9-hknpT7T8If536DEMBg9hyq_4o.' +
    '-.-.cR4HjAs71BiqrhKfct-c12yadqBYkHL_G2pwZBGeqv8.-.' +
    'd744e7951c20e515f8a7f087d738eaaa3567f2c23a25b62715fc1b15a74ede02';
  const cursor = restoreCursor(token);
  await assert.rejects(readResponseTerminal([], {cursor, retrieveStored() { assert.fail('unexpected GET'); }}),
    /previous response ID/);
  assert.equal(cursor.checkpoint(auth), token);
});

test('checkpoint identity survives partial notifications and pending tool output', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const request = { prompt: { id: reply.prompt.id }, stream: true };
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0, 1), { request, cursor }), /before a terminal/);
  const token = cursor.checkpoint(auth);
  assert.ok(token.startsWith('q4t_rc6.') && !token.includes(reply.model));
  for (const patch of [{ model: 'another' }, { created_at: 0 }, { previous_response_id: 'resp_b' }]) {
    for (const saved of [cursor, restoreCursor(token, { responseId: reply.id })]) {
      const event = { ...frames[1], response: { ...frames[1].response, ...patch } };
      await assert.rejects(readResponseTerminal([event], { request, cursor: saved }), /response identity/);
      assert.equal(saved.checkpoint(auth), token);
    }
  }
  const queued = { ...frames[1], response: { id: reply.id, status: 'queued' } };
  await assert.rejects(readResponseTerminal([queued, frames[2]], { request, cursor }), /before a terminal/);
  const prefix = cursor.checkpoint(auth);
  const saved = restoreCursor(prefix, { responseId: reply.id });
  const tail = [...frames.slice(3, -1), { ...frames.at(-1), response: { ...reply, model: 'another' } }];
  await assert.rejects(readResponseTerminal(tail, { request, cursor: saved }), /response identity/);
  assert.equal(saved.checkpoint(auth), prefix);
  assert.equal(await readResponseTerminal(frames.slice(3), { request, cursor: saved }), reply);
  const done = saved.checkpoint(auth);
  assert.deepEqual(done.split('.').slice(-7, -1), prefix.split('.').slice(-7, -1));
  assert.equal(restoreCursor(done, { responseId: reply.id }).terminal, true);
});

test('sparse checkpoints learn omitted identity fields but pin explicit null', async () => {
  for (const first of [{}, { conversation: undefined }, { conversation: null }]) {
    const cursor = new ResponseStreamCursor();
    const start = { type: 'response.created', sequence_number: 0, response: { id: 'resp_a', ...first } };
    await assert.rejects(readResponseTerminal([start], { cursor }), /before a terminal/);
    const saved = restoreCursor(cursor.checkpoint(auth));
    const active = { id: 'resp_a', conversation: { id: 'conv_private' } };
    const event = { type: 'response.in_progress', sequence_number: 1, response: active };
    const pinned = first.conversation === null;
    await assert.rejects(readResponseTerminal([event], { cursor: saved }),
      pinned ? /response identity/ : /before a terminal/);
    assert.equal(saved.sequence_number, pinned ? 0 : 1);
    const token = saved.checkpoint(auth);
    assert.ok(!token.includes('conv_private'));
    assert.equal(restoreCursor(token).checkpoint(auth), token);
  }
});

test('saved prompt settings reject terminal drift without advancing the pending call', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const request = { prompt: { id: reply.prompt.id }, stream: true };
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0, 3), { request, cursor }), /before a terminal/);
  const token = cursor.checkpoint(auth);
  assert.ok(token.startsWith('q4t_rc6.') && !token.includes(reply.prompt.id));
  for (const patch of [{ tool_choice: 'auto' }, { parallel_tool_calls: true },
    { max_tool_calls: 2 }, { text: { format: { type: 'json_object' } } }]) {
    const resumed = restoreCursor(token, { responseId: reply.id });
    const tail = [...frames.slice(3, -1), { ...frames.at(-1), response: { ...reply, ...patch } }];
    await assert.rejects(readResponseTerminal(tail, { request, cursor: resumed }), /Prompt tool setting changed/);
    assert.equal(resumed.checkpoint(auth), token);
  }
  assert.equal(await readResponseTerminal(frames.slice(3), { request, cursor }), reply);
  const done = cursor.checkpoint(auth).split('.');
  assert.equal(done[2].slice(2), token.split('.')[2].slice(2));
  assert.deepEqual(done.slice(7, 9), token.split('.').slice(7, 9));
});

test('inherited prompt format rejects malformed or missing native echoes', async () => {
  const frames = promptFrames(), reply = frames.at(-1).response;
  const request = { prompt: { id: reply.prompt.id }, stream: true };
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0, 3), { request, cursor }), /before a terminal/);
  const token = cursor.checkpoint(auth);
  for (const text of [null, [], {}, { format: null }, { format: {} }, { format: { type: 'other' } }]) {
    const resumed = restoreCursor(token, { responseId: reply.id });
    const tail = [...frames.slice(3, -1), { ...frames.at(-1), response: { ...reply, text } }];
    await assert.rejects(readResponseTerminal(tail, { request, cursor: resumed }), /prompt text/);
    assert.equal(resumed.checkpoint(auth), token);
  }
});

test('optional undefined prompt settings behave like omitted JSON members', async () => {
  const prompt = { id: 'pmpt_docs', version: '1' }, request = { stream: true, prompt };
  for (const extras of [{}, { parallel_tool_calls: false }]) {
    const response = { id: 'resp_a', prompt, status: 'in_progress', output: [], ...extras };
    let reference;
    for (const defaults of [{}, { max_tool_calls: undefined }, { max_tool_calls: undefined,
      text: undefined, tool_choice: undefined }]) {
      const event = { type: 'response.created', sequence_number: 0, response: { ...response, ...defaults } };
      const cursor = new ResponseStreamCursor();
      await assert.rejects(readResponseTerminal([event], { request, cursor }), /before a terminal/);
      const saved = cursor.checkpoint(auth);
      reference ??= saved;
      assert.equal(saved, reference);
      assert.equal(restoreCursor(saved).checkpoint(auth), saved);
    }
  }
});

test('slim prompt learns null then keeps it across another restart', async () => {
  const prompt = { id: 'pmpt_docs', version: '1' }, request = { stream: true, prompt };
  const start = { id: 'resp_a', prompt, status: 'in_progress', output: [] };
  let cursor = new ResponseStreamCursor(), token;
  for (const [sequence_number, type, settings, version] of [
    [0, 'response.created', {}, 'q4t_rc1'], [1, 'response.in_progress', { max_tool_calls: null }, 'q4t_rc2'],
  ]) {
    const event = { type, sequence_number, response: { ...start, ...settings } };
    await assert.rejects(readResponseTerminal([event], { request, cursor }), /before a terminal/);
    token = cursor.checkpoint(auth);
    assert.equal(token.split('.')[0], version);
    cursor = restoreCursor(token);
  }
  await assert.rejects(readResponseTerminal([{ type: 'response.completed', sequence_number: 2,
    response: { ...start, status: 'completed', max_tool_calls: 2 } }], { request, cursor }),
  /Prompt tool setting changed/);
  assert.equal(cursor.checkpoint(auth), token);
});

test('a pending call preserves prompt version and the verified terminal is closed', async () => {
  const frames = promptFrames(), final = frames.at(-1).response;
  const request = { prompt: { id: final.prompt.id }, stream: true, background: true };
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal(frames.slice(0, -1), { request, cursor }), /before a terminal/);
  const token = cursor.checkpoint(auth);
  assert.ok(!token.includes(final.prompt.id));
  const restored = restoreCursor(token, { responseId: final.id });
  assert.deepEqual([restored.sequence_number, restored.prompt_version, restored.terminal], [2, '1', false]);
  const other = { ...final, prompt: { ...final.prompt, version: '2' } };
  await assert.rejects(readResponseTerminal([], { cursor: restored, request, retrieveStored: () => other }), /prompt/);
  assert.equal(restored.checkpoint(auth), token);
  assert.equal(await readResponseTerminal(frames.slice(3), { request, cursor: restored }), final);
  const done = restoreCursor(restored.checkpoint(auth), { responseId: final.id });
  assert.equal(done.terminal, true);
  await assert.rejects(readResponseTerminal(null, { request, cursor: done,
    retrieveStored: () => assert.fail('unexpected GET') }), /after terminal/);
});

test('checkpoints retain output markers and request verification modes', async () => {
  const running = { type: 'response.in_progress', response: { id: 'resp_a' }, sequence_number: 1 };
  const delta = { type: 'response.output_text.delta', sequence_number: 1, delta: 'secret' };
  for (const event of [running, delta]) {
    const cursor = restoreCursor((await checkpointPrefix([event])).checkpoint(auth));
    assert.equal(cursor.saw_output, event === delta);
    await assert.rejects(readResponseTerminal([{ ...running, sequence_number: 2 }], { cursor }), /transition/);
  }
  const request = { stream: true, text: { format: { type: 'json_object' }, verbosity: 'low' } };
  const token = (await checkpointPrefix([], request)).checkpoint(auth);
  for (const [key, value] of Object.entries({ stream: false, include: [], moderation: {}, model: 'new',
    top_logprobs: 1, q4t_audio: {}, prompt_cache_options: {}, text: null, tools: [] })) {
    await assert.rejects(readResponseTerminal([], { request: { ...request, [key]: value }, cursor: restoreCursor(token),
      retrieveStored: () => assert.fail('unexpected GET') }), /changed/);
  }
});

test('a resumed stream keeps the default version through rejected lookups', async () => {
  const frames = promptFrames(), final = frames.at(-1).response;
  const request = { prompt: { id: final.prompt.id }, stream: true, background: true };
  const other = { ...final, prompt: { ...final.prompt, version: '2' } };
  const cursor = new ResponseStreamCursor();
  assert.equal(cursor.prompt_version, null);
  await assert.rejects(readResponseTerminal(frames.slice(0,-1), {
    request, cursor, retrieveStored: async () => other,
  }), /prompt/);
  assert.deepEqual([cursor.sequence_number, cursor.prompt_version], [2, '1']);
  const bad = [...frames.slice(3,-1), { ...frames.at(-1), response: other }];
  await assert.rejects(readResponseTerminal(bad, { cursor, request }), /prompt/);
  assert.deepEqual([cursor.sequence_number, cursor.prompt_version], [2, '1']);
  const restored = new ResponseStreamCursor(cursor.response_id, cursor.sequence_number);
  const pinned = { ...request, prompt: { ...request.prompt, version: cursor.prompt_version } };
  await assert.rejects(readResponseTerminal(bad, { cursor: restored, request: pinned }), /prompt/);
  assert.equal(await readResponseTerminal(frames.slice(3), { request, cursor }), final);
  assert.deepEqual([cursor.sequence_number, cursor.prompt_version], [30, '1']);
});

test('rejecting a progress snapshot keeps the previous prompt checkpoint', async () => {
  const frames = promptFrames(), cursor = new ResponseStreamCursor();
  const first = frames[0].response;
  const bad = { ...first.prompt, version: '2' };
  await assert.rejects(readResponseTerminal([{ ...frames[0], response: { ...first, prompt: bad } }],
    { cursor, request: { prompt: first.prompt } }), /prompt/);
  assert.deepEqual([cursor.sequence_number, cursor.prompt_version], [null, null]);
  const next = { ...frames[1], response: { ...frames[1].response, prompt: bad } };
  await assert.rejects(readResponseTerminal([frames[0], next], { cursor }), /prompt/);
  assert.deepEqual([cursor.sequence_number, cursor.prompt_version], [0, '1']);
});

test('freeze the prompt variables before the first event', async () => {
  const prompt = { id: 'prompt_a', variables: { a: { type: 'input_text', text: 'hello' } } };
  const response = { object: 'response', id: 'r', status: 'completed', output: [],
    prompt: { id: 'prompt_a', variables: { a: { text: 'hello', type: 'input_text' } }, version: '3' } };
  assert.equal(readResponseResource(response, { request: { prompt } }), response);
  async function* changed() {
    prompt.variables.a.text = 'other';
    response.prompt.variables.a.text = 'other';
    yield { type: 'response.completed', response };
  }
  await assert.rejects(readResponseTerminal(changed(), { request: { prompt } }), /prompt/);
});

function fileSearchReceipt() {
  const tool = { type: 'file_search', vector_store_ids: ['vs_a'], max_num_results: 2,
    ranking_options: { score_threshold: 0.75 } };
  const request = { input: 'Find PLE', tools: [tool], include: ['file_search_call.results'] };
  const hit = { file_id: 'file_x', filename: '模型.md', text: 'PLE', score: 0.9,
    attributes: { approved: true, rank: 1, source: 'a' } };
  const item = { type: 'file_search_call', id: 'fs_a', status: 'completed',
    queries: ['PLE SSD'], results: [hit] };
  const end = overrides => ({ object: 'response', id: 'r', status: 'completed',
    output: [{ ...item, ...overrides }] });
  return { tool, request, hit, item, end };
}

test('cancel reads stored search even for a redacted subscription', async () => {
  const {request, end} = fileSearchReceipt();
  Object.assign(request, {include: [], background: true, stream: true});
  const responseId = 'resp_a';
  assert.ok(Object.isFrozen(cancellationInclude));
  assert.ok(!cancellationInclude.includes('web_search_call.results'));
  for (const status of ['completed', 'cancelled']) {
    const snapshot = {...end(), id: responseId, status, store: true, background: true, metadata: {}};
    const client = {responses: {cancel: async (id, options) => {
      assert.equal(id, responseId);
      assert.equal(options.query, undefined);
      return snapshot;
    }}};
    assert.equal(await cancelBackgroundResponse(client, request, {responseId}), snapshot);
    const checks = {request, responseId, retrievalInclude: []};
    assert.deepEqual(responseClientCalls(snapshot, {...checks, retrievalInclude: cancellationInclude}), []);
    assert.throws(() => readResponseResource(snapshot, checks), /file search receipt/);
    snapshot.output[0].results = null;
    await assert.rejects(cancelBackgroundResponse(client, request, {responseId}), /file search receipt/);
    assert.equal(readResponseResource(snapshot, checks), snapshot);
  }
});

test('file search confirms the initial store settings and slot before handoff', () => {
  const { tool, request, end } = fileSearchReceipt();
  const other = { ...tool, vector_store_ids: ['vs_b'] };
  const tools = [tool, { type: 'web_search' }, other];
  request.tools = tools;
  const resource = { ...end(), tools: structuredClone(tools) };
  assert.equal(readResponseResource(resource, { request }), resource);
  readResponseResource(end(), { request });
  readResponseResource(resource);
  for (const rows of [[], tools.slice(0, 2), [...tools].reverse(), [tools[1], tool, other], [...tools, other],
    [{ ...tool, filters: null }, ...tools.slice(1)],
    [{ ...tool, ranking_options: { score_threshold: 0.5 } }, ...tools.slice(1)]]) {
    assert.throws(() => readResponseResource({ ...resource, tools: rows }, { request }), /search declaration/);
  }
  assert.throws(() => readResponseResource({ ...end(), created_at: 1 }, { request }), ResponseStreamProtocolError);
});

test('visible file attributes use native filter types, missing keys and UTF-8 order', () => {
  const { tool, request, hit, end } = fileSearchReceipt();
  const attributes = { rank: 3, text: '𐀀', approved: true };
  const resource = end({ results: [{ ...hit, attributes }] });
  for (const [filters, valid] of [
    [{ key: 'rank', value: 3 }, true], [{ type: 'in', key: 'rank', value: ['3', 3] }, true],
    [{ type: 'nin', key: 'approved', value: [1] }, true], [{ type: 'ne', key: 'approved', value: 1 }, true],
    [{ type: 'gt', key: 'text', value: '\ue000' }, true],
    [{ type: 'and', filters: [] }, true], [{ type: 'or', filters: [] }, false],
    [{ type: 'gte', key: 'approved', value: 1 }, false],
    [{ type: 'ne', key: 'toString', value: '' }, false], [{ type: 'nin', key: 'absent', value: [] }, false],
    [{ type: 'in', key: 'approved', value: [true] }, false],
    [{ type: 'and', filters: Array(256).fill({ key: 'rank', value: 3 }) }, false],
  ]) {
    const read = () => readResponseResource(resource, { request: { ...request, tools: [{ ...tool, filters }] } });
    if (valid) assert.equal(read(), resource);
    else assert.throws(read, ResponseStreamProtocolError);
  }
});

test('all visible file hits fit the same live filter, limit and store', () => {
  const { tool, request, hit, end } = fileSearchReceipt();
  const byRank = { ...tool, filters: { key: 'rank', value: 1 } };
  const byScore = { ...tool, ranking_options: { score_threshold: 0.95 } };
  const other = { ...hit, attributes: { rank: 2 }, score: 1 };
  const resource = end({ results: [hit, other] });
  for (const tools of [[byRank, byScore], [byRank, { ...tool, filters: { key: 'rank', value: 2 } }],
    [{ ...tool, vector_store_ids: [] }]]) {
    const options = { request: { ...request, tools } };
    assert.throws(() => readResponseResource(resource, options), /file search receipt/);
    readResponseResource(end({ results: [] }), options);
    readResponseResource(end({ results: null }), { ...options, retrievalInclude: [] });
  }
  assert.equal(readResponseResource(resource, { request: { ...request, tools: [byScore, tool] } }), resource);
});

test('exact file search operands compare the retained decimal without a Number cast', () => {
  const { tool, request, hit, end } = fileSearchReceipt();
  const exact = JSON.rawJSON('0.70000000000000001');
  request.conversation = 'conv_a';
  const update = { ...tool };
  const record = { id:'t', type:'additional_tools', role:'developer', tools:[update] };
  const opts = { request, toolHistory:{ inherited:{ conversation:'conv_a', items:[record] } } };
  const resource = { ...end(), conversation:{ id:'conv_a' }, tools:request.tools };
  hit.attributes.rank = 0.7;
  for (const [type,value,ok] of [['lt',exact,true],['eq',exact,false],['gte',exact,false],
    ['ne',exact,true], ['in',[exact],false], ['nin',[exact],true], ['in',[exact,0.7],true],
    ['lt',{rawJSON:exact.rawJSON},false], ['lt',JSON.rawJSON('"1"'),false]]) {
    update.filters = {type:'and',filters:[{type,key:'rank',value}]};
    if (ok) assert.equal(readResponseResource(resource,opts),resource);
    else assert.throws(() => readResponseResource(resource,opts), ResponseStreamProtocolError);
  }
  delete update.filters;
  update.ranking_options = { score_threshold:exact };
  hit.score = 0.7;
  assert.throws(() => readResponseResource(resource,opts), /file search receipt/);
  hit.score = 0.7000000000000001;
  assert.equal(readResponseResource(resource,opts),resource);
});

test('exact file search checkpoints agree on exponent notation without rounding', async () => {
  const request = { conversation:'conv_a', input:'read', stream:true, store:true };
  const response = { id:'resp_test', conversation:{ id:'conv_a' } };
  const event = { type:'response.created', response, sequence_number:0 };
  const auth = { key:new Uint8Array(32), scope:'test/file' };
  async function checkpoint(raw) {
    const tool = { type:'file_search', vector_store_ids:['vs_a'],
      ranking_options:{ score_threshold:JSON.rawJSON(raw) } };
    const items = [{ type:'additional_tools', role:'developer', id:'a', tools:[tool] }];
    const toolHistory = { inherited:{ conversation:'conv_a', items } };
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal([event], {cursor,request,toolHistory}), /before a terminal/);
    assert.equal(tool.ranking_options.score_threshold.rawJSON, raw);
    return cursor.checkpoint(auth);
  }
  const expected = await checkpoint('0.70000000000000001');
  assert.equal(await checkpoint('70000000000000001e-17'), expected);
  assert.equal(await checkpoint('7.0000000000000001E-1'), expected);
  assert.notEqual(await checkpoint('70000000000000002e-17'), expected);
});

test('history replaces only the first file search of the same type', () => {
  const { tool, request, hit, end } = fileSearchReceipt();
  const narrowed = { ...tool, max_num_results: 1 };
  const resource = { ...end({ results: [hit, hit] }), tools: [tool] };
  const update = spec => ({ type: 'additional_tools', role: 'developer', tools: [spec] });
  const read = (...input) => readResponseResource(resource, { request: { ...request, input, tools: resource.tools } });
  assert.throws(() => read(update(tool), update(narrowed)), /file search receipt/);
  assert.equal(read(update(narrowed), update(tool)), resource);
  resource.tools.push({ ...tool, vector_store_ids: ['vs_b'] });
  assert.equal(read(update(narrowed)), resource);
});

test('pin search declarations before consuming SDK events', async () => {
  const { tool, request } = fileSearchReceipt();
  const cursor = new ResponseStreamCursor();
  async function* events() {
    tool.vector_store_ids[0] = 'vs_changed';
    yield { type: 'response.created', sequence_number: 0, response: { id: 'r', tools: [tool] } };
  }
  await assert.rejects(readResponseTerminal(events(), { request, cursor }), /search declaration/);
  assert.equal(cursor.response_id ?? null, null);
  assert.equal(cursor.sequence_number ?? null, null);
});

test('visible search attributes and scores preserve their values during JSON or SSE recovery', async () => {
  const { item, hit } = fileSearchReceipt();
  const target = 'resp_bound';
  const attributes = { ...hit, attributes: { rank: 'TOKEN' } };
  const score = { ...hit, score: 'TOKEN' };
  for (const [row,token,valid] of [
    [attributes,'1e23',true], [attributes,'9007199254740992',true],
    [attributes,'9007199254740993',false], [attributes,'3.00000000000000001',false],
    [score,'0.7',true], [score,'0.69999999999999996',true], [score,'1.0',true],
    [score,'0.99999999999999999',false], [score,'1.00000000000000001',false],
    [score,'"0.7"',false], [score,'true',false], [score,'-1e-400',false],
  ]) {
    const rawItem = JSON.stringify({ ...item, results: [row] })
      .replace('"TOKEN"', token);
    for (const stream of [false, true]) {
      const payload = stream ? 'data: {"type":"response.output_item.done","item":' + rawItem + '}\n\n' :
        '{"object":"response","output":[' + rawItem + ']}';
      const response = new Response(payload, { headers: {
        'content-type': stream ? 'text/event-stream' : 'application/json',
      } });
      const stop = new Error('typed SDK boundary');
      let received = false;
      const client = { responses: { retrieve() {
        return {
          responsePromise: Promise.resolve({ response }),
          asResponse: async () => response,
          then(resolve, reject) {
            this.responsePromise.then(async ({ response }) => {
              if (stream) await response.text();
              received = true;
              throw stop;
            }).then(resolve, reject);
          },
        };
      } } };
      const cursor = new ResponseStreamCursor(target, 1);
      const source = { model: 'q4t', input: 'test', stream };
      const read = stream ? resumeStoredResponse(client, source, { cursor }) :
        retrieveStoredResponse(client, source, { responseId: target });
      await assert.rejects(read, e => valid ? e === stop : e instanceof ResponseStreamProtocolError);
      assert.equal(received, valid);
      assert.equal(cursor.sequence_number, 1);
    }
  }
});

test('stored file results use the selected GET projection', () => {
  const { request, hit, end } = fileSearchReceipt();
  const hidden = { ...request, include: [] };
  for (const [options, results] of [[{ request: hidden }, null], [{ request }, [hit]],
    [{ request: hidden, retrievalInclude: request.include }, [hit]], [{ request, retrievalInclude: [] }, null]]) {
    const resource = end({ results });
    assert.equal(readResponseResource(resource, options), resource);
    assert.throws(() => readResponseResource(end({ results: results == null ? [] : null }), options),
      ResponseStreamProtocolError);
  }
  readResponseResource(end({ results: [] }), { request });
  readResponseResource(end({ results: null, status: 'incomplete' }), { request });
  assert.throws(() => readResponseResource(end({ status: 'incomplete' }), { request }), ResponseStreamProtocolError);
});

test('file results honor query, result and per-declaration limits', () => {
  const { tool, request, hit, end } = fileSearchReceipt();
  for (const queries of [[], [''], Array(17).fill('a'), ['你'.repeat(21846)], [false], ['x', '\ud800']]) {
    assert.throws(() => readResponseResource(end({ queries }), { request }), ResponseStreamProtocolError);
  }
  for (const change of [{ file_id: 'f' }, { filename: '' }, { score: true }, { score: -0.1 },
    { score: 1.1 }, { score: 0.7 }, { text: '' }, { text: 3 }, { attributes: { nested: {} } },
    { attributes: { key: '𐀀'.repeat(513) } }]) {
    assert.throws(() => readResponseResource(end({ results: [{ ...hit, ...change }] }), { request }),
      ResponseStreamProtocolError);
  }
  const results = [hit, { ...hit, text: 'second', score: 0.85, attributes: null }];
  readResponseResource(end({ results }), { request });
  for (const tools of [[], [{ ...tool, max_num_results: 1 },
    { ...tool, ranking_options: { score_threshold: 0.95 } }]]) {
    assert.throws(() => readResponseResource(end({ results }), { request: { ...request, tools } }),
      ResponseStreamProtocolError);
  }
});

test('partial terminal does not relax file visibility', () => {
  const { request, end } = fileSearchReceipt();
  for (const terminal of [{ status: 'failed', error: { code: 'server_error', message: 'failure' } },
    { status: 'incomplete', incomplete_details: { reason: 'max_output_tokens' } }, { status: 'cancelled' }]) {
    const resource = { ...end(), ...terminal };
    readResponseResource(resource, { request });
    assert.throws(() => readResponseResource(resource, { request, retrievalInclude: [] }),
      ResponseStreamProtocolError);
  }
});

test('file search preserves identity across chunks and searches', () => {
  const { request, hit, item, end } = fileSearchReceipt();
  for (const grouped of [true, false]) {
    const second = { ...hit, text: 'Another chunk', attributes: null, score: 0.85 };
    const resource = end({ results: [hit] });
    if (grouped) resource.output[0].results.push(second);
    else resource.output.push({ ...item, id: 'fs_b', results: [second] });
    readResponseResource(resource, { request });
    second.filename = 'different.md';
    assert.throws(() => readResponseResource(resource, { request }), ResponseStreamProtocolError);
  }
});

test('hidden hits preserve native file identity', () => {
  const { request, end } = fileSearchReceipt();
  const options = { request: { ...request, include: [] } };
  const message = (id, file_id, filename) => {
    const text = '📄 [file:' + file_id + ']';
    const ref = { type: 'file_citation', file_id, filename, index: [...text].length };
    return { type: 'message', id, role: 'assistant', status: 'completed',
      content: [{ type: 'output_text', text, annotations: [ref] }] };
  };
  const key = 'file_' + 'x'.repeat(123);
  const resource = end({ results: null });
  resource.output.push(message('m1', key, '甲'));
  for (const [file, name] of [[key, '甲'], ['file_other', '乙']]) {
    resource.output[2] = message('m2', file, name);
    readResponseResource(resource, options);
  }
  for (const [file, name] of [[key, '乙'], ['vs_a', '甲'], ['file_a/b', '甲'],
    ['file_文', '甲'], [key + 'x', '甲']]) {
    resource.output[2] = message('m2', file, name);
    assert.throws(() => readResponseResource(resource, options), ResponseStreamProtocolError);
  }
});

test('file citations use preceding hits and Unicode positions', () => {
  const { request, end } = fileSearchReceipt();
  const text = '📄 模型[file:file_x]。';
  const ref = { type: 'file_citation', file_id: 'file_x', filename: '模型.md', index: [...text].length - 1 };
  const part = { type: 'output_text', text, annotations: [ref] };
  const resource = end();
  resource.output.push({ type: 'message', id: 'm', role: 'assistant', status: 'completed', content: [part] });
  readResponseResource(resource, { request });
  for (const change of [{ index: text.length - 1 }, { filename: 'other' }, { file_id: 'file_other' }]) {
    part.annotations = [{ ...ref, ...change }];
    assert.throws(() => readResponseResource(resource, { request }), ResponseStreamProtocolError);
  }
  part.annotations = [ref];
  resource.output.reverse();
  assert.throws(() => readResponseResource(resource, { request }), ResponseStreamProtocolError);
});

test('file search holds its cursor if an SDK object changes after done', async () => {
  for (const field of ['queries', 'text', 'score', 'attributes', 'filename']) {
    const { request, item, end } = fileSearchReceipt();
    function* events() {
      yield { type: 'response.created', response: { id: 'r' }, sequence_number: 0 };
      yield { type: 'response.output_item.added', output_index: 0, sequence_number: 1,
        item: { ...item, queries: [], results: null, status: 'in_progress' } };
      for (const [i, phase] of ['in_progress', 'searching', 'completed'].entries()) {
        yield { type: 'response.file_search_call.' + phase, output_index: 0, item_id: 'fs_a', sequence_number: i + 2 };
      }
      yield { type: 'response.output_item.done', output_index: 0, item, sequence_number: 5 };
      if (field === 'queries') item.queries[0] = 'changed';
      else if (field === 'attributes') item.results[0].attributes.rank = 3;
      else item.results[0][field] = field === 'score' ? 0.8 : 'changed';
      yield { type: 'response.completed', sequence_number: 6, response: end(item) };
    }
    const cursor = new ResponseStreamCursor('r');
    await assert.rejects(readResponseTerminal(events(), { request, cursor }), ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number, 0);
    assert.equal(cursor.terminal, false);
  }
});

function webSearchReceipt() {
  const page = 'https://news.example.org/page';
  const hit = { type: 'image_result', image_url: 'https://cdn.example.org/one', source_website_url: page,
    thumbnail_url: null, thumbnail_width: 64, image_height: 720, caption: '路线' };
  const action = { type: 'search', query: '路线', queries: ['路线', 'PLE'], sources: [{ type: 'url', url: page }] };
  const item = { type: 'web_search_call', id: 'ws_x', status: 'completed', action, results: [hit] };
  const resource = { object: 'response', id: 'r', status: 'completed', output: [item] };
  const tool = { type: 'web_search', search_context_size: 'low', filters: { allowed_domains: ['EXAMPLE.org.'] },
    search_content_types: ['text', 'image'], image_settings: { caption: true, max_results: 1 } };
  const request = { input: 'query', tools: [tool], include: ['web_search_call.action.sources', 'web_search_call.results'] };
  const read = retrievalInclude => readResponseResource(resource, { request, retrievalInclude });
  return { page, hit, action, item, resource, tool, request, read };
}

test('web image sources share one policy', () => {
  const { hit, request, tool, read } = webSearchReceipt();
  read();
  hit.image_url = 'https://cdn.test/one';
  assert.throws(read,ResponseStreamProtocolError);
  // The other declaration allows this image but not its source page.
  request.tools.push({...tool,filters:{allowed_domains:['cdn.test']}});
  assert.throws(read,ResponseStreamProtocolError);
  tool.filters.allowed_domains.push('cdn.test');
  read();
  tool.filters.blocked_domains = ['cdn.test'];
  assert.throws(read,ResponseStreamProtocolError);
});

test('web search checks the selected type and nested options', () => {
  const { resource, tool, read } = webSearchReceipt();
  resource.tools = [Object.fromEntries(Object.entries(tool).reverse())];
  tool.user_location = undefined;
  read();
  for (const change of [{ filters: { allowed_domains: ['news.example.org'] } },
    { image_settings: { max_results: 1, caption: false } }, { external_web_access: false },
    { user_location: null }, { type: 'web_search_2025_08_26' }]) {
    resource.tools = [{ ...tool, ...change }];
    assert.throws(() => read(), /search declaration/);
  }
});

test('web history only replaces declarations of the exact type', () => {
  const { resource, tool, request, read } = webSearchReceipt();
  resource.tools = [tool];
  const other = { ...tool, filters: { allowed_domains: ['different.test'] } };
  request.input = [{ type: 'additional_tools', role: 'developer', tools: [other] }];
  assert.throws(read, /web search receipt/);
  other.type = 'web_search_2025_08_26';
  read();
});

test('web pages and images are independently projected with optional dimensions', () => {
  const { request, resource, read, item, hit, page } = webSearchReceipt();
  assert.equal(read(), resource);
  assert.equal(readResponseResource(resource), resource);
  for (const selection of [[], request.include.slice(0, 1), request.include.slice(1)]) {
    assert.throws(() => read(selection), ResponseStreamProtocolError);
  }
  for (const change of [{ thumbnail_url: 'missing' }, { thumbnail_width: '64' }, { image_height: true },
    { source_website_url: page + '2' }, { caption: '汉'.repeat(1366) }, { extra: 1 }]) {
    item.results = [{ ...hit, ...change }];
    assert.throws(read, ResponseStreamProtocolError);
  }
  item.results = [];
  read();
});

test('web page commands and budget-skipped queries retain their action', () => {
  const { page, action, item, read } = webSearchReceipt();
  item.results = [];
  for (const type of ['open_page', 'find_in_page']) {
    const base = { type, url: page, ...(type === 'find_in_page' ? { pattern: '查' } : {}) };
    item.action = base;
    read();
    for (const edit of [{ sources: [] }, { pattern: '' }, { url: 'file:///tmp/test' },
      { url: 'http://user@example.org/' }, { url: 'https://example.org:0/' },
      { url: 'https://notexample.org/' }, { url: 'https://example.org/a#b' }]) {
      item.action = { ...base, ...edit };
      assert.throws(read, ResponseStreamProtocolError);
    }
  }
  Object.assign(item, { action: { ...action, sources: [] }, status: 'incomplete', results: null });
  read();
  item.results = [];
  assert.throws(read, ResponseStreamProtocolError);
});

test('a single selected web declaration must account for all visible results', () => {
  const { request, tool, item, hit, read } = webSearchReceipt();
  item.results = [hit, { ...hit, image_url: 'https://cdn.example.org/two' }];
  request.tools.push({ ...tool, image_settings: { max_results: 2, caption: false } });
  assert.throws(read, ResponseStreamProtocolError);
  request.tools[1].image_settings.caption = true;
  read();
  request.tool_choice = { type: 'web_search_preview' };
  assert.throws(read, ResponseStreamProtocolError);
  delete request.tool_choice;
  request.tools = [];
  assert.throws(read, ResponseStreamProtocolError);
});

test('web source limits also apply to a search followed by a failure', () => {
  const { resource, action, tool, read } = webSearchReceipt();
  action.sources = Array(5).fill(action.sources[0]);
  assert.throws(read, ResponseStreamProtocolError);
  action.sources.length = 1;
  tool.filters.blocked_domains = ['news.example.org'];
  assert.throws(read, ResponseStreamProtocolError);
  tool.filters.blocked_domains = [];
  Object.assign(resource, { status: 'incomplete', incomplete_details: { reason: 'max_output_tokens' } });
  read();
  assert.throws(() => read([]), ResponseStreamProtocolError);
});

test('web citations support URL order, Unicode and earlier turns', () => {
  const { page, resource, request, action, read } = webSearchReceipt();
  const other = 'https://a.example.org/';
  const first = '[source](<' + page + '>)';
  const text = '📄' + first + '、[source](<' + other + '>)';
  const annotations = [{ type: 'url_citation', url: other, title: 'A',
    start_index: 2 + first.length, end_index: [...text].length },
  { type: 'url_citation', url: page, title: 'B', start_index: 1, end_index: 1 + first.length }];
  resource.output.push({ type: 'message', id: 'm', role: 'assistant', status: 'completed',
    content: [{ type: 'output_text', text, annotations }] });
  assert.throws(read, ResponseStreamProtocolError);
  request.previous_response_id = resource.previous_response_id = 'resp_prior';
  read();
  delete request.previous_response_id;
  delete resource.previous_response_id;
  action.sources.push({ type: 'url', url: other });
  read();
  annotations[1].start_index++;
  assert.throws(read, ResponseStreamProtocolError);
});

test('web stream freezes opening action and image details even with reused SDK objects', async () => {
  const { request, resource, action, hit, item } = webSearchReceipt();
  function* events() {
    yield { type: 'response.created', response: { id: 'r' }, sequence_number: 0 };
    yield { type: 'response.output_item.added', output_index: 0, sequence_number: 1,
      item: { ...item, action: { ...action, sources: [] }, results: null, status: 'in_progress' } };
    for (const [i, phase] of ['in_progress', 'searching', 'completed'].entries()) {
      yield { type: 'response.web_search_call.' + phase, output_index: 0, item_id: 'ws_x', sequence_number: i + 2 };
    }
    yield { type: 'response.output_item.done', output_index: 0, item, sequence_number: 5 };
    hit.image_height++;
    yield { type: 'response.completed', sequence_number: 6, response: resource };
  }
  const cursor = new ResponseStreamCursor('r');
  await assert.rejects(readResponseTerminal(events(), { request, cursor }), /snapshot/);
  assert.equal(cursor.sequence_number, 0);
  assert.equal(cursor.terminal, false);
});

function executionReceipt() {
  const environment = { type: 'container_reference', container_id: 'box' };
  const request = { input: 'read', tools: [{ type: 'shell', environment }] };
  const rows = [{ stdout: '📄Q', stderr: '!', outcome: { type: 'exit', exit_code: 7 } },
    { stdout: '', stderr: '', outcome: { type: 'timeout' } }];
  const action = { commands: ['one', 'two'], max_output_length: 3, timeout_ms: 50 };
  const call = { type: 'shell_call', id: 's', call_id: 'c', status: 'completed', environment, action };
  const item = { type: 'shell_call_output', id: 'o', call_id: 'c', status: 'completed',
    output: rows, max_output_length: 3 };
  const response = { object: 'response', id: 'r', status: 'completed', output: [call, item] };
  return { request, rows, action, call, item, response };
}

test('an unpaired direct shell cannot authorize a structured answer', async () => {
  const { request, response, call, item } = executionReceipt();
  request.text = { format: { type: 'json_object' } };
  const answer = { type: 'message', id: 'm', role: 'assistant', status: 'completed',
    content: [{ type: 'output_text', text: '{"n":3}', annotations: [] }] };
  assert.equal(responseStructuredText({ ...response, output: [call, item, answer] }, { request }), '{"n":3}');
  for (const caller of [null, { type: 'direct' }]) {
    const bad = { ...response, output: [{ ...item, caller }, answer] };
    assert.throws(() => responseStructuredText(bad, { request }), ResponseStreamProtocolError);
    for (const lookup of [true, false]) {
      const cursor = new ResponseStreamCursor('r', 8);
      const event = { type: 'response.completed', sequence_number: 9, response: bad };
      await assert.rejects(readResponseTerminal(lookup ? [] : [event],
        { request, cursor, retrieveStored: async () => bad }), ResponseStreamProtocolError);
      assert.equal(cursor.terminal, false);
      assert.equal(cursor.sequence_number, 8);
    }
  }
});

test('only a prior unsettled program dispatch can omit the shell call', () => {
  const { response, action, call, item } = executionReceipt();
  const parent = { type: 'program', id: 'p', call_id: 'run', code: 'text(1)', fingerprint: 'fp' };
  const caller = { type: 'program', caller_id: 'run' };
  call.caller = caller;
  item.caller = caller;
  const end = { type: 'program_output', id: 'po', call_id: 'run', status: 'completed', result: 'ok' };
  response.output = [item, end];
  const opaque = { previous_response_id: 'r0' };
  const reference = { input: [parent, { type: 'item_reference', id: 's' }] };
  const lookup = source => readResponseResource(response, {
    request: reference, toolHistory: { referenced_items: [source] } });
  assert.equal(readResponseResource(response, { request: { input: [parent, call] } }), response);
  const resumed = { ...response, ...opaque };
  assert.equal(readResponseResource(resumed, { request: opaque }), resumed);
  const receipt = { ...resumed, output: [call, item, end] };
  assert.equal(readResponseResource(receipt, { request: opaque }), receipt);
  for (const status of ['completed', 'failed', 'incomplete']) {
    const late = { ...resumed, output: [call, end, item], status };
    if (status === 'failed') late.error = { code: 'server_error', message: 'failed later' };
    if (status === 'incomplete') late.incomplete_details = { reason: 'max_output_tokens' };
    assert.throws(() => readResponseResource(late, { request: opaque }), ResponseStreamProtocolError);
  }
  assert.equal(lookup(call), response);
  for (const change of [{ commands: ['one'] }, { max_output_length: 4 }, { timeout_ms: null }]) {
    assert.throws(() => lookup({ ...call, action: { ...action, ...change } }), ResponseStreamProtocolError);
  }
  for (const input of [[parent], [parent, { ...call, call_id: 'other' }], [parent, call, item],
    [parent, call, call], [parent, { ...call, environment: { type: 'local' } }],
    [parent, { ...call, caller: { type: 'program', caller_id: 'other' } }]]) {
    assert.throws(() => readResponseResource(response, { request: { input } }), ResponseStreamProtocolError);
  }
  for (const output of [[parent, item, end], [item, parent, end], [end, item]]) {
    assert.throws(() => readResponseResource({ ...resumed, output }, { request: opaque }), ResponseStreamProtocolError);
  }
});

test('visible program history orders and settles commands', () => {
  const { response, call, item } = executionReceipt();
  const parent = { type: 'program', id: 'p', call_id: 'run', code: 'text(1)', fingerprint: 'fp' };
  item.caller = call.caller = { type: 'program', caller_id: 'run' };
  const end = { type: 'program_output', id: 'po', call_id: 'run', status: 'completed', result: 'ok' };
  const ref = { type: 'item_reference', id: 'unknown' };
  const other = { ...call, call_id: 'other' };
  const read = (input, output, extra = {}) => readResponseResource({ ...response, output, ...extra },
    { request: { input, ...extra } });
  for (const [input, output] of [[[call], [item]], [[call, parent], [item, end]],
    [[ref, parent, other], [item, end]], [[parent, call], [end]],
    [[parent, call], [{ ...item, call_id: 'other' }, end]], [[parent, call], [{ ...item, call_id: 'run' }, end]],
    [[ref, parent, call, other], [item, end]],
    [[parent, call, { type: 'function_call', call_id: 'c' }], [item, end]]]) {
    assert.throws(() => read(input, output), ResponseStreamProtocolError);
  }
  assert.throws(() => read([parent, call], [{ ...item, call_id: 'other' }, end],
    { previous_response_id: 'r0' }), ResponseStreamProtocolError);
  read([parent, call], [item, end]);
  read([parent, ref], [item, end]);
  read([parent, call], [{ ...end, status: 'incomplete', result: '{"error":"program_call_budget_exhausted"}' }]);
  for (const limit of [true, -1, 1.5, 2 ** 31]) {
    const invalid = { ...call, action: { ...call.action, timeout_ms: limit } };
    assert.throws(() => read([parent, invalid], [item, end]), ResponseStreamProtocolError);
  }
});

test('shell owners survive late failure', async () => {
  const { request, response, call, item } = executionReceipt();
  const parent = { type: 'program', id: 'p', call_id: 'run', code: 'text(1)', fingerprint: 'fp' };
  const caller = { type: 'program', caller_id: 'run' };
  const c = { ...call, caller }, o = { ...item, caller };
  const program = { input: 'go', tools: [{ type: 'programmatic_tool_calling' },
    { type: 'shell', allowed_callers: ['programmatic'] }] };
  const failed = { ...response, status: 'failed', error: { code: 'server_error', message: 'failed' } };
  assert.equal(readResponseResource(failed, { request }), failed);
  for (const output of [[c, o], [c, o, parent],
    [parent, { ...c, call_id: 'run' }, { ...o, call_id: 'run' }]]) {
    const cursor = new ResponseStreamCursor('r', 8);
    const event = { type: 'response.failed', sequence_number: 9, response: { ...failed, output } };
    await assert.rejects(readResponseTerminal([event], { request: program, cursor }), ResponseStreamProtocolError);
    assert.deepEqual([cursor.terminal, cursor.sequence_number], [false, 8]);
  }
  for (const environment of [{ type: 'local' }, { type: 'container_reference', container_id: 'wrong' }]) {
    for (const resource of [response, failed]) {
      assert.throws(() => readResponseResource(resource,
        { request: { input: 'go', tools: [{ type: 'shell', environment }] } }), ResponseStreamProtocolError);
    }
  }
});

test('a program keeps one workspace after consumption', () => {
  const { response, call, item } = executionReceipt();
  const parent = { type: 'program', id: 'p', call_id: 'run', code: 'text(1)', fingerprint: 'fp' };
  item.caller = call.caller = { type: 'program', caller_id: 'run' };
  const end = { type: 'program_output', id: 'po', call_id: 'run', status: 'completed', result: 'ok' };
  const second = { ...call, id: 's2', call_id: 'c2' };
  const changed = { ...second, environment: { type: 'container_reference', container_id: 'other' } };
  const other = { ...item, id: 'o2', call_id: 'c2' };
  const tools = [{ type: 'programmatic_tool_calling' }, { type: 'shell', allowed_callers: ['programmatic'] }];
  const read = (input, output, declarations = tools) =>
    readResponseResource({ ...response, output }, { request: { input, tools: declarations } });
  for (const [history, prefix] of [[[], [parent, call, item]], [[parent, call, item], []]]) {
    read(history, [...prefix, second, other, end]);
    assert.throws(() => read(history, [...prefix, changed, other, end]), ResponseStreamProtocolError);
  }
  const next = { ...parent, id: 'p2', call_id: 'run2' }, caller = { ...call.caller, caller_id: 'run2' };
  read([], [parent, call, item, end, next, { ...changed, caller }, { ...other, caller }]);
  read([parent, call, item], [second, other, end], []);
  const local = { ...tools[1], environment: { type: 'local' } };
  assert.throws(() => readResponseResource({ ...response, output: [item, end], previous_response_id: 'r0' },
    { request: { previous_response_id: 'r0', tools: [tools[0], local] } }), ResponseStreamProtocolError);
  for (const bad of [{ ...item, caller }, { ...item, status: 'incomplete' }, { ...item, output: item.output.slice(1) }]) {
    assert.throws(() => read([parent, call, bad], [end]), ResponseStreamProtocolError);
  }
  assert.throws(() => read([parent, call], [item, end], [tools[0], { ...tools[1], environment: changed.environment }]),
    ResponseStreamProtocolError);
});

test('cursor binds shell history and consumption', async () => {
  const { response, call, item } = executionReceipt();
  const parent = { type: 'program', id: 'p', call_id: 'run', code: 'text(1)', fingerprint: 'fp' };
  item.caller = call.caller = { type: 'program', caller_id: 'run' };
  const saved = { ...response, output: [item] };
  const request = { input: [parent, call] };
  const created = { type: 'response.created', sequence_number: 0, response: { id: 'r' } };
  for (const input of [request.input, [parent, call, item],
    [parent, { ...call, action: { ...call.action, max_output_length: 8 } }],
    [parent, { ...call, action: { ...call.action, commands: ['other', 'two'] } }]]) {
    const cursor = new ResponseStreamCursor('r');
    await assert.rejects(readResponseTerminal([created], { request: { input }, cursor }), /before a terminal/);
    const resume = () => readResponseTerminal([], { request, cursor, retrieveStored: () => saved });
    if (input === request.input) assert.equal(await resume(), saved);
    else await assert.rejects(resume(), /changed/);
    assert.deepEqual([cursor.terminal, cursor.sequence_number], [false, 0]);
  }
});

test('shell receipts bind command count, timeout and character budget', () => {
  const { request, response, action, call, rows } = executionReceipt();
  const read = () => readResponseResource(response, { request });
  read();
  for (const change of [{ timeout_ms: null }, { commands: ['one'] }, { max_output_length: 4 }]) {
    call.action = { ...action, ...change };
    assert.throws(read, ResponseStreamProtocolError);
  }
  call.action = action;
  rows[0].stderr = '!!';
  assert.throws(read, ResponseStreamProtocolError);
});

test('interrupted shell keeps seen commands and committed channels', async () => {
  const { request, response, call, item, rows } = executionReceipt();
  const output = { ...item, status: 'incomplete', output: [] };
  const partial = { ...response, status: 'failed', output: [call, output],
    error: { code: 'server_error', message: 'stopped' } };
  const fragment = { type: 'response.shell_call_output_content.delta', item_id: 'o', output_index: 1,
    command_index: 0, sequence_number: 9, delta: { stdout: 'Q', stderr: '!' } };
  const row = { type: 'response.shell_call_output_content.done', item_id: 'o', output_index: 1,
    command_index: 0, sequence_number: 10, output: rows.slice(0, 1) };
  const close = { type: 'response.output_item.done', output_index: 1, item: output, sequence_number: 10 };
  const retained = { ...partial, output: [call, { ...output, output: rows.slice(0, 1) }] };
  async function read(events, resource, bad = false) {
    const cursor = new ResponseStreamCursor('r', 8);
    const lookup = () => readResponseTerminal(events, { request, cursor, retrieveStored: () => resource });
    if (bad) await assert.rejects(lookup(), ResponseStreamProtocolError);
    else assert.equal(await lookup(), resource);
    assert.deepEqual([cursor.terminal, cursor.sequence_number], [false, 8]);
  }
  await read([fragment], partial);
  await read([{ ...fragment, delta: { stdout: '📄Q', stderr: '!!' } }], partial, true);
  const single = { ...call, action: { ...call.action, commands: ['only'] } };
  const extra = { ...fragment, command_index: 1, sequence_number: 11 };
  await read([fragment, row, extra], { ...retained, output: [single, retained.output[1]] }, true);
  await read([fragment], { ...partial, output: [call, { ...output, max_output_length: 4 }] }, true);
  await read([fragment, close], partial);
  await read([fragment, row], retained);
  await read([fragment, row], partial, true);
  await read([{ ...fragment, command_index: 1 }], partial, true);
  await read([fragment, row, { ...fragment, command_index: 1, sequence_number: 11 }], retained);
  await read([{ ...fragment, delta: { stderr: '?' } }, row], retained, true);
  await read([{ ...fragment, delta: { stdout: 'wrong' } }], retained, true);
  const opened = { type: 'response.output_item.added', output_index: 1, sequence_number: 9,
    item: { ...output, status: 'in_progress', call_id: 'wrong' } };
  await read([opened], partial, true);
  const command = { type: 'response.shell_call_command.delta', output_index: 0,
    command_index: 0, sequence_number: 9, delta: 'one' };
  await read([command], partial);
  await read([{ ...command, delta: 'wrong' }], partial, true);
  for (const item_id of [null, 'other']) await read([{ ...command, item_id }], partial, true);
});

test('interrupted execution cannot still be running', () => {
  const { response, call, item } = executionReceipt();
  const partial = { ...response, status: 'failed', error: { code: 'server_error', message: 'stopped' } };
  const code = { type: 'code_interpreter_call', id: 'ci', container_id: 'box', code: 'value', outputs: null };
  for (const output of [[{ ...call, status: 'in_progress' }],
    [call, { ...item, status: 'in_progress', call_id: 'other' }],
    [{ ...code, status: 'in_progress' }], [{ ...code, status: 'interpreting' }]]) {
    assert.throws(() => readResponseResource({ ...partial, output }), ResponseStreamProtocolError);
  }
});

test('consumed program output inherits its budget and settles once', () => {
  const { response, call, item } = executionReceipt();
  const parent = { type: 'program', id: 'p', call_id: 'run', code: 'text(1)', fingerprint: 'fp' };
  item.caller = call.caller = { type: 'program', caller_id: 'run' };
  delete item.max_output_length;
  response.output = [{ type: 'program_output', id: 'po', call_id: 'run', status: 'completed', result: 'ok' }];
  const history = [parent, call, item];
  assert.equal(readResponseResource(response, { request: { input: history } }), response);
  const smaller = { ...call, action: { ...call.action, max_output_length: 2 } };
  const local = { ...smaller, environment: { type: 'local' } };
  const direct = { ...smaller, caller: { type: 'direct' } }, directResult = { ...item, caller: { type: 'direct' } };
  const ref = { type: 'item_reference', id: 'hidden' };
  for (const input of [[parent, local, item], [ref, item], [ref, call, item]]) {
    assert.equal(readResponseResource(response, { request: { input } }), response);
  }
  for (const input of [[parent, smaller, item], [...history, { ...item, id: 'again' }],
    [parent, smaller, { ...smaller, id: 'again' }, item],
    [parent, { ...call, call_id: null }, item], [parent, call, { ...item, call_id: null }],
    [parent, item], [call, parent, item], [direct, directResult, parent],
    [direct, directResult, { ...directResult, id: 'again' }, parent],
    [parent, call, item, { ...call, id: 'again' }], [parent, call, directResult],
    [parent, ref, item, { ...item, id: 'again' }],
    [...history, { ...item, id: 'again', caller: { type: 'program', caller_id: 'other' } }]]) {
    assert.throws(() => readResponseResource(response, { request: { input } }), ResponseStreamProtocolError);
  }
});

test('program shell history distinguishes local and missing environment', () => {
  const { response, call, item } = executionReceipt();
  const parent = { type: 'program', id: 'p', call_id: 'run', code: 'text(1)', fingerprint: 'fp' };
  const caller = { type: 'program', caller_id: 'run' };
  const result = { ...item, caller };
  response.output = [{ type: 'program_output', id: 'po', call_id: 'run', status: 'completed', result: 'ok' }];
  delete call.environment;
  const base = { ...call, caller };
  for (const row of [base, { ...base, environment: null }, { ...base, environment: { type: 'auto' } },
    { ...base, environment: { type: 'local', container_id: 'box' } }]) {
    const request = { input: [parent, row, result] };
    assert.throws(() => readResponseResource(response, { request }), ResponseStreamProtocolError);
  }
  for (const row of [call, { ...call, environment: null }]) {
    assert.equal(readResponseResource(response, { request: { input: [row, item, parent] } }), response);
  }
});

test('resume inside a shell command and check both channels across fallback', async () => {
  const { request, response, item, rows } = executionReceipt();
  const frame = (step, sequence_number, command_index, data) => ({
    type: 'response.shell_call_output_content.' + step, output_index: 1, command_index, sequence_number,
    item_id: 'o', ...data });
  const events = [frame('delta', 9, 0, { delta: { stdout: 'Q', stderr: '!' } }),
    frame('done', 10, 0, { output: [rows[0]] }), frame('done', 11, 1, { output: [rows[1]] }),
    { type: 'response.output_item.done', output_index: 1, sequence_number: 12, item },
    { type: 'response.completed', sequence_number: 13, response }];
  for (const count of [1, 2, 3, 4, 5]) {
    const cursor = new ResponseStreamCursor('r', 8);
    assert.equal(await readResponseTerminal(events.slice(0, count), {
      request, cursor, retrieveStored: () => response }), response);
    assert.equal(cursor.terminal, count === 5);
  }
  for (const delta of [{ stdout: 'X' }, { stdout: '' }, { stderr: '?' }, { other: '!' }]) {
    const cursor = new ResponseStreamCursor('r', 8);
    await assert.rejects(readResponseTerminal([{ ...events[0], delta }, ...events.slice(1)], { request, cursor }),
      ResponseStreamProtocolError);
    assert.equal(cursor.sequence_number, 8);
  }
});

test('interrupted interpreter checks code and identity', async () => {
  const request = { input: 'read', tools: [{ type: 'code_interpreter', container: { type: 'auto' } }] };
  const item = { type: 'code_interpreter_call', id: 'ci', container_id: 'box', code: 'value', outputs: null,
    status: 'incomplete' };
  const saved = { object: 'response', id: 'r', status: 'failed', output: [item],
    error: { code: 'server_error', message: 'error' } };
  const opening = { ...item, status: 'in_progress', code: null };
  const start = { type: 'response.output_item.added', item: opening, sequence_number: 4, output_index: 0 };
  const progress = { type: 'response.code_interpreter_call.in_progress', item_id: 'ci', output_index: 0,
    sequence_number: 5 };
  const delta = { ...progress, type: 'response.code_interpreter_call_code.delta', sequence_number: 6, delta: 'value' };
  const end = { ...progress, type: 'response.code_interpreter_call_code.done', sequence_number: 7, code: 'value' };
  async function read(events) {
    const previous = events[0].sequence_number - 1;
    const cursor = new ResponseStreamCursor('r', previous);
    try {
      return await readResponseTerminal(events, { request, cursor, retrieveStored: () => saved });
    } finally {
      assert.deepEqual([cursor.terminal, cursor.sequence_number], [false, previous]);
    }
  }
  assert.equal(await read([start, progress, delta, end]), saved);
  assert.equal(await read([progress, delta, end]), saved);
  assert.equal(await read([{ ...delta, delta: 'alue' }, end]), saved);
  for (const events of [[start, progress, { ...delta, delta: 'wrong' }],
    [progress, { ...delta, delta: 'alue' }], [progress, { ...delta, delta: 'alue' }, end],
    [start, progress, delta, { ...end, code: 'other' }], [{ ...start, item: { ...opening, container_id: 'other' } }],
    [start, { ...progress, type: 'response.code_interpreter_call.completed' }]]) {
    await assert.rejects(read(events), ResponseStreamProtocolError);
  }
});

test('interpreter logs respect projection and container even on late failure', () => {
  const logs = [{ type: 'logs', logs: '异常\n' }];
  const item = { type: 'code_interpreter_call', id: 'ci', code: 'raise Exception()', status: 'failed',
    container_id: 'box', outputs: logs };
  const request = { input: 'run', tools: [{ type: 'code_interpreter', container: 'box' }] };
  const response = { object: 'response', id: 'r', status: 'completed', output: [item] };
  const options = { request, retrievalInclude: ['code_interpreter_call.outputs'] };
  for (const status of ['completed', 'cancelled']) {
    const resource = { ...response, status };
    readResponseResource(resource, options);
    assert.throws(() => readResponseResource(resource, { request }), ResponseStreamProtocolError);
  }
  for (const edit of [{ container_id: 'wrong' }, { outputs: null }, { outputs: [...logs, ...logs] },
    { outputs: [{ type: 'logs', logs: 'a'.repeat((68 << 10) + 1) }] }]) {
    assert.throws(() => readResponseResource({ ...response, output: [{ ...item, ...edit }] }, options),
      ResponseStreamProtocolError);
  }
});

test('signed agent settings must match before any lookup', async () => {
  const settings = { enabled: true, max_concurrent_subagents: 2 };
  const cursor = await checkpointPrefix([], { input: 'delegate', multi_agent: settings });
  const token = cursor.checkpoint(auth);
  for (const change of [{}, { multi_agent: { enabled: false } },
    { multi_agent: { ...settings, max_concurrent_subagents: 1 } }]) {
    const restored = restoreCursor(token);
    await assert.rejects(readResponseTerminal([], { cursor: restored, request: { input: 'delegate', ...change },
      retrieveStored: () => assert.fail('unexpected lookup') }), /tool settings changed/);
    assert.equal(restored.checkpoint(auth), token);
  }
});

function delegatedFixture() {
  const request = { input: 'delegate', multi_agent: { enabled: true } };
  const target = 'root/reader';
  const done = { agent_name: target, parent: 'root', status: 'completed', output: '37' };
  const child = { type: 'message', id: 'm', role: 'assistant', status: 'completed',
    agent: { agent_name: target }, content: [{ type: 'output_text', text: '37', annotations: [] }] };
  function pair(action, args, value, owner = 'root') {
    const ident = { action, call_id: action, agent: { agent_name: owner } };
    const part = { type: 'output_text', text: typeof value === 'string' ? value : JSON.stringify(value) };
    return [{ ...ident, type: 'multi_agent_call', id: 'a_' + action, arguments: JSON.stringify(args) },
      { ...ident, type: 'multi_agent_call_output', id: 'b_' + action, output: [part] }];
  }
  function read(...output) {
    const end = { object: 'response', id: 'r', status: 'completed', output };
    assert.equal(readResponseResource(end, { request }), end);
  }
  return { target, done, child, pair, read };
}

test('original tool choice required accepts agent receipts', () => {
  const {pair} = delegatedFixture();
  const request = {input:'delegate',multi_agent:{enabled:true},tool_choice:'required'};
  const end = {object:'response',id:'r',status:'completed',output:pair('list_agents',{},{agents:[]})};
  assert.equal(readResponseResource(end,{request}),end);
  assert.throws(() => readResponseResource({...end,output:[]},{request}),/Required/);
  request.tools = [{type:'function',name:'other'}];
  assert.equal(readResponseResource(end,{request}),end);
  request.tool_choice = {type:'allowed_tools',mode:'auto',tools:request.tools};
  assert.throws(() => readResponseResource(end,{request}),ResponseStreamProtocolError);
  const web = {type:'web_search'};
  for (const tool_choice of ['required',web,{type:'allowed_tools',mode:'required',tools:[web]}]) {
    const opts = {request:{input:'go',tools:[web],tool_choice}};
    assert.throws(() => readResponseResource({...end,output:[]},opts),/Required/);
    const refusal = {...end,output:[{type:'message',role:'assistant',content:[{type:'refusal',refusal:'No'}]}]};
    assert.equal(readResponseResource(refusal,opts),refusal);
  }
});

test('agent receipts check wire fields and reusable IDs', () => {
  const { pair, read } = delegatedFixture();
  const [call, result] = pair('list_agents', {}, { agents: [] });
  const limit = 'é'.repeat(128);
  read({ ...call, call_id: limit, id: limit }, { ...result, call_id: limit });
  for (const change of [{ agent: { agent_name: 'root', id: null } }, { status: null }, { agent: null },
    { unrelated: true }, { model_extra: {} }, { id: limit + 'x' }, { call_id: limit + 'x' }]) {
    assert.throws(() => read({ ...call, ...change }, result), ResponseStreamProtocolError);
    assert.throws(() => read(call, { ...result, ...change }), ResponseStreamProtocolError);
  }
});

test('interrupted agent output checks only visible items', () => {
  const { target, done, child, pair } = delegatedFixture();
  const request = { input: 'delegate', multi_agent: { enabled: true } };
  const [call, result] = pair('wait_agent', { target }, done);
  const [, wrong] = pair('wait_agent', { target }, { ...done, output: '88' });
  for (const status of ['failed', 'cancelled', 'incomplete']) {
    const end = { object: 'response', id: 'r', status, output: [call, child] };
    assert.equal(readResponseResource(end, { request }), end);
    end.output.push(result);
    assert.equal(readResponseResource(end, { request }), end);
    for (const output of [[{ ...call, status: null }], [{ ...call, action: 'unknown' }],
      [{ ...child, agent: { agent_name: target, extra: true } }],
      [{ ...call, arguments: '{' }], [result], [call, child, wrong],
      [call, { ...result, call_id: 'other' }], [call, result, { ...result, id: 'd' }]]) {
      assert.throws(() => readResponseResource({ ...end, output }, { request }), ResponseStreamProtocolError);
    }
  }
});

test('wait requires the visible child turn', () => {
  const { target, done, child, pair, read } = delegatedFixture();
  const [call, result] = pair('wait_agent', { target }, done);
  const { content, ...missing } = child;
  const split = ['3', '7'].map(text => ({ ...content[0], text }));
  read(call, result);
  read(call, child, result, { ...child, id: 'parent', agent: { agent_name: 'root' }, content: split });
  for (const item of [missing, { ...child, content: [] }, { ...child, content: split },
    { ...child, content: [{ type: 'refusal', refusal: '37', text: '88' }] }]) {
    assert.throws(() => read(call, item, result), ResponseStreamProtocolError);
    assert.throws(() => read(child, call, { ...item, id: 'next' }, result), ResponseStreamProtocolError);
  }
  for (const value of [{ error: 'tool_call_budget_exhausted' },
    { agent_name: target, parent: 'root', status: 'queued' }]) {
    const [, receipt] = pair('wait_agent', { target }, value);
    assert.throws(() => read(call, child, receipt), ResponseStreamProtocolError);
  }
  const [, error] = pair('wait_agent', { target }, { error: 'executor error' });
  read(child, call, error);
});

test('nested agent identity is a path', () => {
  const { done, child, pair, read } = delegatedFixture();
  for (const depth of [15, 16, 511]) {
    const owner = 'root' + ('/' + 'a'.repeat(64)).repeat(depth);
    const target = owner + '/' + 'b'.repeat(64);
    const [call, result] = pair('wait_agent', { target }, { ...done, agent_name: target, parent: owner }, owner);
    read(call, { ...child, agent: { agent_name: target } }, result);
    if (depth === 511) {
      assert.throws(() => read({ ...child, agent: { agent_name: target + 'x' } }), ResponseStreamProtocolError);
    }
  }
});

test('wait matches the visible answer and rejects duplicate result keys', () => {
  const { target, done, child, pair, read } = delegatedFixture();
  const [call, result] = pair('wait_agent', { target }, done);
  read(call, child, result);
  for (const value of [{ ...done, output: '88' }, { ...done, parent: 'other' },
    { ...done, agent_name: 'root/other' }, '{"error":"a","error":"b"}']) {
    const [, wrong] = pair('wait_agent', { target }, value);
    assert.throws(() => read(call, child, wrong), ResponseStreamProtocolError);
  }
  const partial = { ...child, status: 'incomplete', content: [{ type: 'refusal', refusal: 'no' }] };
  const [, receipt] = pair('wait_agent', { target }, { ...done, status: 'incomplete', output: 'no' });
  read(call, partial, receipt);
});

test('new task cannot reuse an old answer', () => {
  const { target, done, child, pair, read } = delegatedFixture();
  const wait = pair('wait_agent', { target }, done);
  read(...wait);
  for (const [action, args] of [['spawn_agent', { name: 'reader', task: 'read' }],
    ['followup_task', { target, task: 'retry' }]]) {
    const start = pair(action, args, { agent_name: target, parent: 'root', status: 'queued' });
    read(...start, child, ...wait);
    assert.throws(() => read(...start, ...wait), ResponseStreamProtocolError);
  }
});

test('agent list, interruption and delivery are distinct', () => {
  const { target, done, child, pair, read } = delegatedFixture();
  read(child, ...pair('list_agents', {}, { agents: [done] }));
  assert.throws(() => read(...pair('list_agents', {}, { agents: [done, done] })), ResponseStreamProtocolError);
  read(...pair('interrupt_agent', { target }, { agent_name: target, parent: 'root', status: 'interrupted' }));
  const args = { target: 'root', message: 'ok' };
  read(...pair('send_message', args, { target: 'root', status: 'delivered' }, target));
  assert.throws(() => read(...pair('send_message', args, done, target)), ResponseStreamProtocolError);
});

const pollAuth = {scope:'tenant/lookup', key:Buffer.alloc(32,'p')};
const pollBody = {input:'private record', background:true, stream:true, store:true};
const pollResource = {object:'response', id:'resp_poll', status:'queued', background:true,
  output:[], store:true, metadata:{}};

async function pollNotice(pending, fields = {max_output_tokens:48, model:'q4t'}) {
  const client = {responses:{retrieve:async () => ({...pollResource,...fields})}};
  let saved;
  await assert.rejects(retrieveStoredResponse(client,pollBody,{responseId:'resp_poll',pending}),
    e => (saved=e) instanceof ResponsePending);
  return saved;
}

test('pending receipt has the Python request pin', async () => {
  const metadata = {'2':'a','10':'b','😀':'first','\ue000':'last'};
  const body = {...pollBody,temperature:0.00001,metadata};
  let token, requests = 0;
  const client = {responses:{retrieve:async () => {
    requests++;
    return {...pollResource,temperature:0.00001,metadata};
  }}};
  const options = {responseId:'resp_poll'};
  await assert.rejects(retrieveStoredResponse(client,body,options), notice => {
    token = notice.checkpoint(pollAuth);
    return notice instanceof ResponsePending;
  });
  assert.equal(token.split('.')[2],'9c45fc3ba134d0e87c91335f9939180ae6e4a96ba42342a81d6add65590f3dce');
  const pending = ResponsePending.fromCheckpoint(token,{...pollAuth,...options});
  for (const change of [{temperature:1.1e-5},{metadata:{...metadata,'2':'b'}}]) {
    await assert.rejects(retrieveStoredResponse(client,{...body,...change},{...options,pending}),
      ResponseStreamProtocolError);
  }
  assert.equal(requests,1);
});

test('pending receipt restored with the issuing scope before another SDK request', async () => {
  const prior = await pollNotice();
  const token = prior.checkpoint(pollAuth);
  assert.ok(token.startsWith('q4t_rp1.') && token.length <= 512 && !token.includes(pollBody.input));
  const auth = {...pollAuth,responseId:'resp_poll'};
  const saved = ResponsePending.fromCheckpoint(token,auth);
  assert.equal(saved.checkpoint(pollAuth),token);
  assert.throws(()=>new ResponsePending('resp_poll','queued').checkpoint(auth));
  for (const bad of [{key:Buffer.alloc(32,'k')},{scope:'wrong'},{responseId:'resp_q'}]) {
    assert.throws(()=>ResponsePending.fromCheckpoint(token,{...auth,...bad}));
  }
  for (const bad of [token+'0','q4t_rc6.'+token.slice(8)]) assert.throws(()=>ResponsePending.fromCheckpoint(bad,auth));
  let requests = 0;
  const client = {responses:{cancel:async () => { requests++; }}};
  for (const [change,options] of [[{max_output_tokens:null},{}],[{input:'changed'},{}],[{},{multiAgent:true}],
    [{},{beta:true}],[{},{responseId:'resp_wrong'}],[{},{pending:new ResponsePending('resp_poll','queued')}]]) {
    await assert.rejects(cancelBackgroundResponse(client,{...pollBody,...change},
      {responseId:'resp_poll',pending:saved,...options}), ResponseStreamProtocolError);
  }
  const changed = ResponsePending.fromCheckpoint(token,auth);
  changed.status = 'in_progress';
  await assert.rejects(cancelBackgroundResponse(client,pollBody,
    {responseId:'resp_poll',pending:changed}),ResponseStreamProtocolError);
  assert.equal(requests,0);
  assert.equal(saved.checkpoint(pollAuth),token);
});

test('pending receipt carries earlier identity through sparse progress and cancellation', async () => {
  const pending = await pollNotice(await pollNotice(),{status:'in_progress'});
  const token = pending.checkpoint(pollAuth);
  const options = {pending,responseId:'resp_poll'};
  for (const patch of [{status:'queued'},{status:'in_progress',max_output_tokens:49},{status:'completed'},
    {status:'completed',max_output_tokens:48,model:'other'}]) {
    const client = {responses:{retrieve:async () => ({...pollResource,...patch})}};
    await assert.rejects(retrieveStoredResponse(client,pollBody,options),ResponseStreamProtocolError);
  }
  const reply = {...pollResource, status:'cancelled',max_output_tokens:48,model:'q4t'};
  let sends = 0;
  const client = {responses:{cancel:async () => ++sends === 1 ? {...reply,max_output_tokens:1024} : reply}};
  await assert.rejects(cancelBackgroundResponse(client,pollBody,options),ResponseStreamProtocolError);
  assert.equal(pending.checkpoint(pollAuth),token);
  assert.equal(await cancelBackgroundResponse(client,pollBody,options),reply);
  assert.equal(sends,2);
});

test('pending receipt and stream cursor must agree before a GET', async () => {
  const pending = await pollNotice(), cursor = new ResponseStreamCursor('resp_poll');
  const frame = {type:'response.created',sequence_number:0,response:{id:'resp_poll',max_output_tokens:49}};
  await assert.rejects(readResponseTerminal([frame],{request:pollBody,cursor}),/before a terminal/);
  const before = cursor.checkpoint(pollAuth);
  let requests = 0;
  const client = {responses:{retrieve:async () => { requests++; }}};
  for (const read of [resumeStoredResponse,replayStoredResponse])
    await assert.rejects(read(client,pollBody,{cursor,pending}),/Pending receipt/);
  assert.equal(requests,0);
  assert.equal(cursor.checkpoint(pollAuth),before);
});


function budgetEvent(sequence_number, patch = {}) {
  const response = {id:'resp_a', ...patch};
  if (sequence_number === 2) Object.assign(response,{object:'response',status:'completed',output:[]});
  return {type:['response.created','response.in_progress','response.completed'][sequence_number],
    sequence_number,response};
}

test('effective output limit survives disconnect and restored cursor', async () => {
  const auth = {scope:'turns',key:Buffer.alloc(32,'q')};
  for (const options of [{},{max_output_tokens:null},{max_output_tokens:48}]) {
    const request = {input:'read', ...options}, cursor = new ResponseStreamCursor();
    const first = budgetEvent(0,{max_output_tokens:48});
    await assert.rejects(readResponseTerminal([first,budgetEvent(1)],{request,cursor}),/before a terminal/);
    const token = cursor.checkpoint(auth);
    assert.ok(token.startsWith('q4t_rc6.'));
    for (const saved of [cursor,ResponseStreamCursor.fromCheckpoint(token,{responseId:'resp_a',...auth})]) {
      for (const patch of [{},{max_output_tokens:null},{max_output_tokens:1024}]) {
        await assert.rejects(readResponseTerminal([budgetEvent(2,patch)],{request,cursor:saved}),
          ResponseStreamProtocolError);
        assert.equal(saved.checkpoint(auth),token);
      }
      const final = budgetEvent(2,{max_output_tokens:48});
      assert.equal(await readResponseTerminal([final],{request,cursor:saved}),final.response);
      assert.equal(saved.terminal,true);
    }
  }
});

test('effective output limit checked before ID or pending lookup', async () => {
  for (const max_output_tokens of [0,-1,1.5,true,'1',null,2**31]) {
    const cursor = new ResponseStreamCursor();
    await assert.rejects(readResponseTerminal([budgetEvent(0,{max_output_tokens})],{cursor}),/accepted output limit/);
    assert.equal(cursor.response_id,null);
  }
  const first = budgetEvent(0,{max_output_tokens:1}), early = budgetEvent(1,{max_output_tokens:2});
  await assert.rejects(readResponseTerminal([first,early],{retrieveStored(){assert.fail('unexpected GET');}}),
    /accepted output limit/);
  await assert.rejects(readResponseTerminal([first],{retrieveStored:() => budgetEvent(2,{max_output_tokens:2}).response}),
    /accepted output limit/);
});

test('effective output limit learned on a verified GET leaves stream position unchanged', async () => {
  const cursor = new ResponseStreamCursor(), auth = {scope:'turns',key:Buffer.alloc(32,'q')};
  const reply = budgetEvent(2, {max_output_tokens:48}).response;
  await assert.rejects(readResponseTerminal([budgetEvent(0),budgetEvent(1)], {
    cursor,retrieveStored:()=>({...reply, max_output_tokens:32, id:'resp_other'})
  }),ResponseStreamProtocolError);
  assert.ok(!cursor.checkpoint(auth).startsWith('q4t_rc6.'));
  assert.equal(await readResponseTerminal([], {cursor,retrieveStored:()=>reply}),reply);
  const token = cursor.checkpoint(auth);
  assert.deepEqual([cursor.sequence_number,cursor.terminal],[1,false]);
  assert.ok(token.startsWith('q4t_rc6.'));
  const saved = ResponseStreamCursor.fromCheckpoint(token,{responseId:'resp_a',...auth});
  await assert.rejects(readResponseTerminal([budgetEvent(2,{max_output_tokens:1024})],{cursor:saved}),
    /accepted output limit/);
  assert.equal(saved.checkpoint(auth),token);
  assert.deepEqual(await readResponseTerminal([budgetEvent(2,{max_output_tokens:48})],{cursor:saved}),reply);
});

test('effective output limit required before binding a full terminal ID', async () => {
  const cursor = new ResponseStreamCursor();
  await assert.rejects(readResponseTerminal([{...budgetEvent(2), sequence_number:0}],{
    cursor,request:{input:'read',max_output_tokens:48}
  }),ResponseStreamProtocolError);
  assert.equal(cursor.response_id,null);
});

test('effective output limit cross-language vectors and late binding', async () => {
  const auth = {scope:'turns',key:Buffer.alloc(32,'q')};
  const tokens = JSON.parse(readFileSync(new URL(
    '../../tests/fixtures/responses_fields/output_limit_checkpoints.json',import.meta.url)));
  assert.equal(tokens.length,2);
  assert.equal(tokens[1].length,512);
  for (const [i,token] of tokens.entries()) {
    const saved = ResponseStreamCursor.fromCheckpoint(token,{responseId:'resp_a',...auth});
    assert.equal(saved.checkpoint(auth),token);
    assert.equal(saved.sequence_number,i ? Number.MAX_SAFE_INTEGER : 1);
  }
  const [old] = JSON.parse(readFileSync(new URL(
    '../../tests/fixtures/responses_fields/turn_checkpoints.json',import.meta.url)));
  const cursor = ResponseStreamCursor.fromCheckpoint(old,{responseId:'resp_a',...auth});
  assert.equal(cursor.checkpoint(auth),old);
  const receipt = {id:'rs_private', type:'reasoning', action:'removed', reason:'turn_boundary'};
  const step = budgetEvent(2,{max_output_tokens:1,input_transformations:[receipt]});
  assert.equal(await readResponseTerminal([step],{cursor}),step.response);
  assert.ok(cursor.checkpoint(auth).startsWith('q4t_rc6.'));
});
