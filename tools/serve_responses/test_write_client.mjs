import assert from 'node:assert/strict';
import test from 'node:test';
import {createHash} from 'node:crypto';
import {fileOperationClient, readVerifiedFile, verifyFileContent} from './write_client.mjs';
import {createUploadOnce, addUploadPartOnce, createFileOnce, recoverFileWrite, recoverUploadPart} from './write_client.mjs';
import {cancelChatKitSessionOnce, cancelJobOnce, cancelUploadOnce, completeUploadOnce,
        countResponseInputTokens, createDecision, createEmbeddings, createModeration,
        deleteResponseOnce, readBatchSnapshot, readCancellationStatus, readChatKitSessionStatus,
        readContainerVisibility, readConversationItem, readConversationItemPage,
        readResponseInputPage, readVectorActivity, recoverBatchWrite,
        recoverUploadWrite, singleWriteClient, verifyCompletedUpload} from './write_client.mjs';

const url = 'https://q4t.invalid/v1';
const opts = {method:'post', path:'/containers'};
test('a derived SDK cannot inject environment headers or a project during a file read', () => {
  const {client} = fixture({_options:{},project:null,organization:null});
  const reader = fileOperationClient(client);
  const injected = {'x-scope':'next'};
  reader.withOptions = () => ({...reader,_options:{defaultHeaders:injected},project:'next',organization:'next'});
  const child = fileOperationClient(reader);
  assert.equal(child.project,null);
  assert.equal(child.organization,null);
  assert.equal(child._options.defaultHeaders,undefined);
  assert.equal(injected['x-scope'],'next');
});

test('file read defaults keep multi-value fields independent of the application', () => {
  const values = ['original','scope'];
  const fields = {'x-project':values};
  for (const defaults of [fields, Object.entries(fields), new Map(Object.entries(fields))]) {
    const {client} = fixture({_options:{defaultHeaders:defaults}});
    const copy = fileOperationClient(client)._options.defaultHeaders;
    values[0] = 'other';
    const stored = copy instanceof Map ? copy.get('x-project') :
      Array.isArray(copy) ? copy[0][1] : copy['x-project'];
    assert.deepEqual(stored,['original','scope']);
    assert.equal(fields['x-project'][0], 'other');
    values[0] = 'original';
  }
});

test('a write view keeps an empty query after the caller changes defaults', async () => {
  const defaults = {};
  const {client} = fixture({_options:{defaultQuery:defaults}});
  const view = singleWriteClient(client);
  defaults.beta = 'true';
  assert.deepEqual(view._options.defaultQuery,{});
  assert.deepEqual(defaults,{beta:'true'});
});

function fixture(overrides = {}) {
  const attempts = [];
  const client = {
    withOptions(options) {
      assert.deepEqual(options, {maxRetries:0});
      return {
        withOptions: client.withOptions,
        baseURL:url, buildURL:path => url+path,
        async request(input, retries) {
          assert.equal(retries, 0);
          attempts.push(await input);
          return 'answer';
        },
        ...overrides,
      };
    },
  };
  return {client, attempts};
}

test('malformed or mixed input groups are rejected before submission', async () => {
  let calls = 0;
  const {client} = fixture({post() { calls++; }});
  for (const input of [[], [true], ['a',[1]], [[-1]], [null], [''], [[1],[]], Array(2)]) {
    await assert.rejects(createEmbeddings(client, {input, model:'m'}), TypeError);
  }
  for (const input of [[], [1], ['ok',{type:'text'}], Array(33).fill('x'), [{}],
                       [{type:'text'}], [{type:'image_url', image_url:'invalid'}]]) {
    await assert.rejects(createModeration(client, {input}), TypeError);
  }
  assert.equal(calls, 0);
});

test('explicit floats keep signed zero and reject rounded endpoints', async () => {
  const original = '{"object":"list","model":"m","data":[{"object":"embedding","index":0,' +
    '"embedding":[1,-0.0]}],"usage":{"prompt_tokens":1,"total_tokens":1}}';
  const run = raw => {
    const {client} = fixture({post:() => ({
      asResponse:async () => new Response(raw, {headers:{'content-type':'application/json'}}),
    })});
    return createEmbeddings(client, {model:'m',input:'x',dimensions:2,encoding_format:'float'});
  };
  for (const zero of ['-0.0','-0','-0e1']) {
    const values = (await run(original.replace('-0.0', zero))).data[0].embedding;
    assert.deepEqual(values, [1,-0]);
  }
  for (const n of ['1.0000000000000001','-1.0000000000000001','0.99999999999999999']) {
    await assert.rejects(run(original.replace('[1,', '['+n+',')), TypeError);
  }
});

test('text embedding usage respects both per-item and aggregate bounds', async () => {
  for (const [n, maximum] of [[1,8192], [2,16384], [37,300000]]) {
    const input = n === 1 ? 'x' : Array(n).fill('x');
    const data = Array.from({length:n}, (_, index) => ({object:'embedding',index,embedding:'AACAPw=='}));
    const run = total => {
      const usage = {prompt_tokens:total,total_tokens:total};
      const {client} = fixture({post:() => ({
        asResponse:async () => Response.json({object:'list',model:'m',data,usage}),
      })});
      return createEmbeddings(client, {model:'m', input, dimensions:1});
    };
    assert.equal((await run(maximum)).data.length, n);
    await assert.rejects(run(maximum+1), TypeError);
  }
});

test('token IDs form one input and default encoding leaves the request unchanged', async () => {
  const body = {model:'alias', input:[1,2], dimensions:1};
  const data = {object:'list', model:'m', usage:{prompt_tokens:2,total_tokens:2},
    data:[{object:'embedding',index:0,embedding:'AACAPw=='}]};
  const signal = new AbortController().signal;
  const {client} = fixture({post(path, opts) {
    assert.equal(path, '/embeddings');
    assert.equal(opts.signal, signal);
    assert.equal(opts.body.encoding_format, 'base64');
    return {asResponse:async () => Response.json(data)};
  }});
  const options = {signal, expectedModel:'m'};
  const reply = await createEmbeddings(client, body, options);
  assert.deepEqual(reply.data[0].embedding, [1]);
  assert.ok(!Object.hasOwn(body, 'encoding_format'));
  for (const input of [[[1],[2]], [1]]) {
    await assert.rejects(createEmbeddings(client, {...body, input}, options), TypeError);
  }
});

test('one moderation content group cannot authorize a two-string batch', async () => {
  const categories = ['harassment','harassment/threatening','hate','hate/threatening','illicit',
    'illicit/violent','self-harm','self-harm/instructions','self-harm/intent','sexual','sexual/minors',
    'violence','violence/graphic'];
  const fields = value => Object.fromEntries(categories.map(k => [k,value]));
  const row = {flagged:false, categories:fields(false), category_scores:fields(0),
    category_applied_input_types:fields(['text'])};
  const obj = {id:'modr_one', model:'m', results:[row]};
  const {client} = fixture({post(path) {
    assert.equal(path, '/moderations');
    return {asResponse:async () => Response.json(obj)};
  }});
  const batch = ['one','two'];
  const input = batch.map(text => ({type:'text', text}));
  assert.deepEqual(await createModeration(client, {input}), obj);
  await assert.rejects(createModeration(client, {input:batch}), TypeError);
  row.category_scores.hate = 0.5;
  await assert.rejects(createModeration(client, {input}), TypeError);
});

test('a refusal keeps its position and a following choice keeps its type', async () => {
  const signal = new AbortController().signal;
  const question = {type:'choice',instructions:'Select one',choices:[{value:true},{value:'true'}]};
  const request = {model:'m',input:'record',questions:[
    {name:'ok',type:'predicate',instructions:'Agree?'},question]};
  const choice = {name:null,type:'choice',choice:true,confidence:0.3,
    probabilities:[{value:true,probability:0.8},{value:'true',probability:0.2}]};
  const usage = {input_tokens:12,output_tokens:2,total_tokens:14,
    input_tokens_details:{cached_tokens:3,cache_write_tokens:2},output_tokens_details:{reasoning_tokens:0}};
  const obj = {model:'m',answers:[{name:'ok',type:'refusal'},choice],usage};
  const {client} = fixture({post(path, options) {
    assert.equal(path, '/decisions');
    assert.deepEqual(options, {signal,body:request});
    return {asResponse:async () => Response.json(obj)};
  }});
  assert.deepEqual(await createDecision(client, request, {signal}), obj);
  for (const selected of [1, 'true', false]) {
    choice.choice = selected;
    await assert.rejects(createDecision(client, request, {signal}), TypeError);
  }
});

test('a tied Decision selects the first typed alternative', async () => {
  for (const [x,y] of [[true,'true'], ['true',true]]) {
    const choices = [{value:x},{value:y}];
    const body = {model:'m',input:'a',questions:[{type:'choice',instructions:'choose',choices}]};
    const answer = {type:'choice',name:null,choice:x,confidence:0.3,
      probabilities:choices.map(option => ({...option,probability:0.5}))};
    const usage = {input_tokens:12,output_tokens:1,total_tokens:13,
      input_tokens_details:{cached_tokens:3,cache_write_tokens:2},output_tokens_details:{reasoning_tokens:0}};
    const reply = {model:'m',answers:[answer],usage};
    const {client} = fixture({post:() => ({asResponse:async () => Response.json(reply)})});
    assert.deepEqual(await createDecision(client, body), reply);
    answer.choice = y;
    await assert.rejects(createDecision(client, body), TypeError);
  }
});

test('invalid Decision alternatives do not reach the SDK', async () => {
  let calls = 0;
  const {client} = fixture({post() { calls++; }});
  for (const group of [[], [false], [1,'one'], [false,false], Array(256).fill('a')]) {
    const choices = group.map(value => ({value}));
    await assert.rejects(createDecision(client, {model:'m', input:'a',
      questions:[{type:'choice',instructions:'choose',choices}]}), TypeError);
  }
  assert.equal(calls, 0);
});

test('input counts select one endpoint before sending the original body', async () => {
  const signal = new AbortController().signal;
  const sent = [];
  const {client} = fixture({post(path, options) {
    sent.push([path, options]);
    return {asResponse:async () => Response.json({object:'response.input_tokens', input_tokens:0})};
  }});
  for (const [request, beta] of [[null,false], [[],false], [{},1], [{},'false']]) {
    await assert.rejects(countResponseInputTokens(client, request, {beta}), TypeError);
  }
  for (const options of [{multiAgent:1}, {multiAgent:null}, {multi_agent:true}, {headers:{}}, []]) {
    await assert.rejects(countResponseInputTokens(client, {}, options), TypeError);
  }
  assert.equal(await countResponseInputTokens(client, {}, {beta:true, signal}), 0);
  assert.equal(await countResponseInputTokens(client, {}, {multiAgent:true, signal}), 0);
  assert.deepEqual(sent, [
    ['/responses/input_tokens?beta=true', {body:{}, signal}],
    ['/responses/input_tokens', {body:{}, signal, headers:{'OpenAI-Beta':'responses_multi_agent=v1'}}],
  ]);
});

test('input counts reject lossy integers and require the exact response envelope', async () => {
  let raw;
  const {client} = fixture({post(path) {
    assert.equal(path, '/responses/input_tokens');
    return {asResponse:async () => new Response(raw, {headers:{'content-type':'application/json'}})};
  }});
  const start = '{"object":"response.input_tokens","input_tokens":';
  for (const token of ['true', 'null', '"68"', '-1', '9007199254740992', '68.0000000000000001',
                       '1e-400', '67,"input\\u005ftokens":68']) {
    raw = start + token + '}';
    await assert.rejects(countResponseInputTokens(client, {}), TypeError);
  }
  for (raw of ['{}', '[]', '{"object":"response","input_tokens":0}', start + '0,"extra":null}']) {
    await assert.rejects(countResponseInputTokens(client, {}), TypeError);
  }
  raw = start + '9007199254740991}';
  assert.equal(await countResponseInputTokens(client, {}), Number.MAX_SAFE_INTEGER);
});

test('input page validation also classifies malformed JSON and repeated fields', async () => {
  const {InputPageError} = await import('./write_client.mjs');
  for (const raw of ['{"object":"list","data":[{"id":"first","id":"second"}]}',
    '{"object":',new Uint8Array([0xff]),'{"data":[{"type":"mcp_list_tools","tools":[9007199254740993]}]}']) {
    const {client} = fixture({get() {
      return {asResponse:async () => new Response(raw,{headers:{'Content-Type':'application/json'}})};
    }});
    await assert.rejects(readResponseInputPage(client,'resp_1'),InputPageError);
  }
});

test('input page transport errors keep their identity after a failed fetch or body read', async () => {
  for (const stage of ['fetch','body']) {
    const error = new TypeError('disconnected');
    let calls = 0;
    const {client} = fixture({get() {
      ++calls;
      return {asResponse:async () => {
        if (stage === 'fetch') throw error;
        const wire = Response.json({});
        wire.arrayBuffer = async () => { throw error; };
        return wire;
      }};
    }});
    await assert.rejects(readResponseInputPage(client,'resp_1'),actual => actual === error);
    assert.equal(calls,1);
  }
});

test('ChatKit read requires the original grant and an advertised status endpoint', async () => {
  const route = {method:'GET', path:'/v1/chatkit/sessions/{session_id}/status',
    retention_after_expiry_seconds:86400, client_secret:false};
  const capabilities = {chatkit:{selector:'chatkit_beta=v1', session_status:route}};
  const signal = new AbortController().signal;
  const options = {expiresAt:17, capabilities, signal};
  const row = {object:'q4t.chatkit.session_status', id:'cksess_x', status:'cancelled', expires_at:17};
  let calls = 0, data = row;
  const {client} = fixture({get(path, opts) {
    calls++;
    assert.equal(path, '/chatkit/sessions/cksess_x/status');
    assert.deepEqual(opts, {signal, maxRetries:0, headers:{'OpenAI-Beta':'chatkit_beta=v1'},
      fetchOptions:{redirect:'error'}});
    return {asResponse:async () => Response.json(data)};
  }});
  for (const opts of [{}, {...options, expiresAt:0}, {...options, capabilities:{}},
    {...options, capabilities:{chatkit:{...capabilities.chatkit, session_status:{...route,client_secret:0}}}}]) {
    await assert.rejects(readChatKitSessionStatus(client, row.id, opts), TypeError);
  }
  await assert.rejects(readChatKitSessionStatus(client, 'cksess_x/cancel', options), TypeError);
  assert.equal(calls, 0);
  assert.deepEqual(await readChatKitSessionStatus(client, row.id, options), row);
  assert.equal(calls, 1);
  for (const delta of [{id:'cksess_y'}, {expires_at:18}, {status:'canceled'},
    {client_secret:'hidden'}, {object:'chatkit.session'}]) {
    data = {...row, ...delta};
    await assert.rejects(readChatKitSessionStatus(client, row.id, options), TypeError);
  }
});

test('input pages capture the committed prefix before awaiting a reply', async () => {
  const processedIds = ['item_B','item_A'];
  let count = 0;
  const {client} = fixture({get(path, opts) {
    count++;
    assert.equal(path, '/responses/resp_x/input_items');
    assert.deepEqual(opts.query,{order:'asc',limit:20,after:'item_A'});
    processedIds.length = 0;
    const item = {type:'message',id:'item_B',role:'user',content:[]};
    return {asResponse:async () => Response.json({object:'list',data:[item],first_id:'item_B',
      last_id:'item_B',has_more:false})};
  }});
  await assert.rejects(readResponseInputPage(client,'resp_x',{order:'asc',processedIds}), /history/);
  assert.equal(count,1);
});

test('input pages require one valid bounded progress list', async () => {
  const item = {type:'message',id:'item_B',role:'user',content:[]};
  const page = {object:'list',data:[item],first_id:'item_B',last_id:'item_B',has_more:false};
  let payload = page;
  const queries = [];
  const {client} = fixture({get(path, opts) {
    queries.push(opts.query);
    return {asResponse:async () => Response.json(payload)};
  }});
  const prior = Object.freeze(Array.from({length:4096},(_,i) => 'p'+i));
  const read = options => readResponseInputPage(client,'resp_x',options);
  for (const processedIds of [null,'a',{},[1],['a','a'],['a',''],['a','b\n'],Array(2),[...prior,'x']])
    await assert.rejects(read({processedIds}),TypeError);
  const empty = [];
  empty[empty.length - 1] = 'a';
  for (const processedIds of [[],empty,['a','b']])
    await assert.rejects(read({processedIds,after:'a'}),TypeError);
  assert.equal(queries.length,0);
  let reads = 0;
  const prefix = ['a'];
  Object.defineProperty(prefix,0,{get() { return ++reads === 1 ? 'a' : 'b'; }});
  assert.deepEqual(await read({processedIds:prefix,after:'a'}),page);
  assert.equal(queries.at(-1).after,'a');
  assert.equal(reads,1);
  assert.deepEqual(await read({processedIds:[],after:null}),page);
  assert.ok(!Object.hasOwn(queries.at(-1),'after'));
  assert.deepEqual(await read({processedIds:prior.slice(0,-1),after:prior.at(-2)}),page);
  await assert.rejects(read({processedIds:prior}),/limit/);
  payload = {...page,has_more:true};
  await assert.rejects(read({processedIds:prior.slice(0,-1)}),/limit/);
  payload = {...page,data:[],first_id:'',last_id:''};
  assert.deepEqual((await read({processedIds:prior})).data,[]);
  assert.equal(queries.length,6);
});

test('input pages keep the original selector and explicit cursor', async () => {
  const page = {object:'list', data:[{type:'message', id:'item_B', role:'user',
    content:[{type:'input_text',text:'hello'}]}], first_id:'item_B',
    last_id:'item_B', has_more:false};
  const query = {limit:1, order:'asc', include:['file_search_call.results'], after:'item_A'};
  const signal = new AbortController().signal;
  let count = 0;
  const {client} = fixture({get(path, opts) {
    count++;
    assert.equal(path, '/responses/resp_a/input_items');
    assert.equal(opts.signal, signal);
    assert.equal(opts.maxRetries, 0);
    assert.equal(opts.fetchOptions.redirect, 'error');
    assert.deepEqual(opts.query, {...query, beta:'true'});
    assert.equal(opts.headers['OpenAI-Beta'], 'responses_multi_agent=v1');
    return {asResponse:async () => Response.json(page)};
  }});
  assert.deepEqual(await readResponseInputPage(client, 'resp_a',
    {...query, beta:true, multiAgent:true, signal}), page);
  assert.equal(count, 1);
});

test('input pages reject repeated IDs, malformed cursors and invalid options', async () => {
  const page = {object:'list', data:[{type:'message', id:'item_B', role:'user',
    content:[{type:'input_text',text:'hello'}]}], first_id:'item_B',
    last_id:'item_B', has_more:false};
  const empty = {...page, data:[], first_id:'', last_id:''};
  let value = empty;
  const {client} = fixture({get:() => ({asResponse:async () => Response.json(value)})});
  assert.deepEqual(await readResponseInputPage(client, 'resp_a'), empty);
  for (value of [{...empty, has_more:true}, {...page, object:'response'}, {...page, first_id:'item_X'},
    {...page, last_id:'item_X'}, {...page, has_more:1}, {...page, data:[...page.data,...page.data]},
    {...page, data:[{id:'item_B', type:''}]}]) {
    await assert.rejects(readResponseInputPage(client, 'resp_a'), TypeError);
  }
  value = page;
  await assert.rejects(readResponseInputPage(client, 'resp_a', {after:'item_B'}), TypeError);
  for (const options of [{limit:0}, {limit:true}, {limit:101}, {order:'up'}, {after:'item_?'},
    {include:'x'}, {include:[null]}, {beta:1}, {multiAgent:'false'}, {query:{}}]) {
    await assert.rejects(readResponseInputPage(client, 'resp_a', options), TypeError);
  }
  await assert.rejects(readResponseInputPage(client, 'resp_a?beta=true'), TypeError);
});

test('one malformed item rejects the page before committing progress', async () => {
  const processedIds = ['start'];
  const first = {id:'one',type:'compaction',encrypted_content:'stored'};
  const good = {id:'two',type:'function_call_output',status:'completed',output:'ok'};
  const page = {object:'list',data:[first,good],has_more:true,first_id:'one',last_id:'two'};
  let calls = 0, value = page;
  const {client} = fixture({get() {
    calls++;
    return {asResponse:async () => Response.json(value)};
  }});
  assert.deepEqual(await readConversationItemPage(client,'conv_a',{processedIds}),page);
  const bad = [{id:'two',type:'constructor'},{id:'two',type:'function_call_output',output:'ok'},
    {...good,type:[]},{...good,output:null},{...good,status:'pending'},{...good,extra:false},
    {id:'two',type:'message',content:'old'}];
  for (value of [{...page,extra:true},...bad.map(row => ({...page,data:[first,row]}))]) {
    await assert.rejects(readConversationItemPage(client,'conv_a',{processedIds}),TypeError);
    await assert.rejects(readResponseInputPage(client,'resp_a',{after:'start',beta:true}),TypeError);
    assert.deepEqual(processedIds,['start']);
  }
  assert.equal(calls,17);
});

test('check agent arguments before accepting page progress', async () => {
  const prior = ['start'];
  const prefix = {id:'one',type:'compaction',encrypted_content:'stored'};
  const call = {type:'multi_agent_call', id:'two', call_id:'🌱'.repeat(64), action:'wait_agent',
    arguments:' {"target":"root/worker","created_at":1.00000000000000001} '};
  const result = {type:'multi_agent_call_output', id:'two', call_id:'c', action:'list_agents', output:[]};
  const ordinary = {type:'function_call',id:'two',call_id:'c',status:'completed',
    name:'read',arguments:'invalid model text'};
  let page, attempts = 0;
  const {client} = fixture({get() {
    attempts++;
    return {asResponse:async () => Response.json(page)};
  }});
  async function read(item) {
    page = {object:'list', first_id:'one', last_id:'two', data:[prefix,item], has_more:true};
    const value = await readResponseInputPage(client, 'resp_a', {multiAgent:true, beta:true, processedIds:prior});
    assert.deepEqual(value, page);
  }
  for (const item of [call, result, ordinary, {...call,arguments:'{"n":1e9999}'}]) await read(item);
  for (const item of [{...call,call_id:call.call_id+'a'}, {...result,call_id:''},
    ...['[]', 'null', 'invalid', '{"v":NaN}', '{"v":"\\ud800"}', '{"v":[{"k":0,"\\u006b":1}]}',
      '{"x":'+'['.repeat(64)+'0'+']'.repeat(64)+'}'].map(args => ({...call,arguments:args}))]) {
    await assert.rejects(read(item), TypeError);
    assert.deepEqual(prior, ['start']);
  }
  await read(call);
  assert.equal(attempts, 14);
});

test('beta alone does not select agent fields', async () => {
  const item = {id:'call',type:'multi_agent_call',action:'list_agents',call_id:'c',arguments:'{}'};
  const page = {object:'list',first_id:'call',last_id:'call',has_more:false,data:[item]};
  const {client} = fixture({get:() => ({asResponse:async () => Response.json(page)})});
  for (const beta of [false,true]) {
    await assert.rejects(readResponseInputPage(client,'resp_a',{beta}),TypeError);
    assert.deepEqual(await readResponseInputPage(client,'resp_a',{beta,multiAgent:true}), page);
  }
  await assert.rejects(readConversationItemPage(client,'conv_a'),TypeError);
});

test('single conversation item uses the exact target and original selection once', async () => {
  const signal = new AbortController().signal;
  const field = 'reasoning.encrypted_content';
  const item = {id:'i',type:'reasoning',summary:[],encrypted_content:'x'};
  const include = [field];
  let calls = 0;
  const {client} = fixture({get(path, options) {
    calls++;
    assert.equal(path, '/conversations/conv_A/items/i');
    assert.equal(options.signal, signal);
    assert.equal(options.maxRetries, 0);
    assert.equal(options.fetchOptions.redirect, 'error');
    include.length = 0;
    assert.deepEqual(options.query, {include:[field]});
    return {asResponse:async () => Response.json(item)};
  }});
  assert.deepEqual(await readConversationItem(client,'conv_A','i',{include,signal}), item);
  for (const bad of ['', '..', 'p/q', 'a?b', 'a#b', 'a%2F', 'a\n', 'x'.repeat(129), null])
    await assert.rejects(readConversationItem(client,'conv_A',bad), TypeError);
  await assert.rejects(readConversationItem(client,'conv_A/x','i'), TypeError);
  await assert.rejects(readConversationItem(client,'conv_A','i',{include:['']}), TypeError);
  await assert.rejects(readConversationItem(client,'conv_A','i',{limit:1}), TypeError);
  assert.equal(calls, 1);
});

test('single conversation item rejects mismatches, wrong projections and propagates loss', async () => {
  const item = {id:'i',type:'function_call_output',output:[{type:'input_image',file_id:'f'}],call_id:'c'};
  const ok = {...item,status:'completed'};
  const shell = {id:'i',type:'local_shell_call_output',output:'',call_id:'c'};
  const mismatch = {id:'i',type:'mcp_approval_response',approve:true,request_id:'req_A',approval_request_id:'req_B'};
  for (const row of [ok,shell,{...shell,call_id:''},mismatch,item,{...ok,id:'j'},{...ok,type:'constructor'},{...ok,type:[]},
      {...ok,output:[{type:'input_image'}]},{id:'i',type:'reasoning',summary:[],encrypted_content:'x'},null]) {
    let calls = 0;
    const {client} = fixture({get(path,opts) {
      calls++;
      assert.deepEqual(opts.query, {});
      return {asResponse:async () => {
        if (row === null) throw new Error('lost');
        return Response.json(row);
      }};
    }});
    const result = readConversationItem(client,'conv_A','i');
    if (row === ok || row === shell) assert.deepEqual(await result, row);
    else if (row === null) await assert.rejects(result, /lost/);
    else await assert.rejects(result, TypeError);
    assert.equal(calls, 1);
  }
});

test('history masks only message images and captures the requested projection before awaiting', async () => {
  const selection = 'message.input_image.image_url';
  const include = [selection], processedIds = ['A'];
  const image = {type:'input_image', detail:'auto', image_url:'https://example.org/p'};
  const page = {object:'list', first_id:'B', last_id:'B', has_more:true,
    data:[{id:'B', type:'message', role:'user', status:'completed', content:[image]}]};
  let gets = 0;
  const {client} = fixture({get(path, opts) {
    gets++;
    if (gets === 1) assert.deepEqual(opts.query.include, [selection]);
    else assert.equal(opts.query.include, undefined);
    return {asResponse:async () => Response.json(page)};
  }});
  const shown = readResponseInputPage(client, 'resp_x', {beta:true, include});
  include.length = 0;
  assert.deepEqual(await shown, page);
  const hidden = readConversationItemPage(client, 'conv_x', {processedIds, include});
  include.push(selection);
  await assert.rejects(hidden, /history media/);
  assert.deepEqual(processedIds, ['A']);
  image.image_url = null;
  assert.deepEqual(await readResponseInputPage(client, 'resp_x'), page);
  assert.equal(gets, 3);
});

test('screenshot source depends on requested view', async () => {
  const include = ['computer_call_output.output.image_url'];
  const row = {id:'B', type:'computer_call_output', call_id:'c', status:'completed'};
  const page = {object:'list', data:[row], first_id:'B', last_id:'B', has_more:true};
  const processedIds = ['A'];
  const file = {file_id:'a'.repeat(128)}, url = {image_url:'data:image/png;base64,AQ=='};
  let reads = 0;
  const {client} = fixture({get() {
    ++reads;
    return {asResponse:async () => Response.json(page)};
  }});
  for (const [selected, source] of [[[], {}], [[], file], [include, file], [include, url]]) {
    row.output = {type:'computer_screenshot', ...source};
    assert.deepEqual(await readResponseInputPage(client, 'resp_x', {include:selected}), page);
  }
  for (const [selected, source] of [[[], url], [[], {file_id:'a/b'}], [include, {}],
      [include, {file_id:'a'.repeat(129)}], [include, {...file, ...url}],
      [include, {image_url:'AB=='}], [include, {image_url:null}]]) {
    row.output = {type:'computer_screenshot', ...source};
    await assert.rejects(readConversationItemPage(client, 'conv_x',
      {processedIds, include:selected}), /history/);
    assert.deepEqual(processedIds, ['A']);
  }
  assert.equal(reads, 11);
});

test('tool media needs one valid source, strings containing JSON stay opaque', async () => {
  for (const type of ['function_call_output', 'custom_tool_call_output']) {
    const image = {type:'input_image', detail:'original', image_url:'data:image/png;base64,AQ=='};
    const file = {type:'input_file', file_id:null, file_data:'', filename:'a.txt'};
    const meta = type === 'function_call_output' ? {status:'completed'} : {};
    const row = {id:'B', type, call_id:'b', ...meta, output:[image, file]};
    const page = {object:'list', first_id:'A', last_id:'B', has_more:false,
      data:[{type, id:'A', call_id:'a', ...meta, output:'[{"type":"input_file"}]'}, row]};
    let gets = 0;
    const {client} = fixture({get() {
      gets++;
      return {asResponse:async () => Response.json(page)};
    }});
    assert.deepEqual(await readConversationItemPage(client, 'conv_x'), page);
    for (const item of page.data) item.status = 'completed';
    assert.deepEqual(await readResponseInputPage(client, 'resp_x'), page);
    for (const bad of [{...image, file_id:'file_x'}, {...image, image_url:null},
      {...image, image_url:'AB=='}, {...file, file_id:'file_x'}, {...file, prompt_cache_breakpoint:false},
      {...file, filename:'文'.repeat(342)}, {type:'input_file', file_url:'http://a@host'}, {type:'input_file'}]) {
      row.output = [image, bad];
      gets = 0;
      await assert.rejects(readResponseInputPage(client, 'resp_x', {after:'earlier'}), /history media/);
      assert.equal(gets, 1);
    }
  }
});

test('function result keeps optional input fields in both public histories', async () => {
  const image = {type:'input_image', image_url:'https://example.org/a'};
  const file = {type:'input_file', file_url:null, filename:null, file_data:'YQ==', prompt_cache_breakpoint:null};
  const fn = 'function_call_output', custom = 'custom_tool_call_output';
  const page = {object:'list', first_id:'A', last_id:'A', has_more:false,
    data:[{type:fn, id:'A', call_id:'a', status:'completed', output:[image, file]}]};
  const {client} = fixture({get:() => ({asResponse:async () => Response.json(page)})});
  assert.deepEqual(await readConversationItemPage(client, 'conv_x'), page);
  assert.deepEqual(await readResponseInputPage(client, 'resp_x', {beta:true}), page);
  for (const [type, part] of [[fn, {...image, detail:null}], [fn, {...file, file_data:null}],
    [fn, {...file, file_url:'https://example.org'}], [custom, image], [custom, file], ['message', file]]) {
    const row = type === 'message' ? {role:'user',content:[part]} : {call_id:'a',output:[part]};
    if (type !== custom) row.status = 'completed';
    page.data = [{type, id:'A', ...row}];
    await assert.rejects(readConversationItemPage(client, 'conv_x'), /history media/);
  }
});

test('structured history distinguishes numeric and opaque members', async () => {
  const search = {type:'web_search',search_content_types:['image'],image_settings:{max_results:'bound',caption:false}};
  const fn = {type:'function',name:'q',strict:false,defer_loading:false,
    parameters:{max_results:'opaque',type:[null],action:false}};
  const item = {id:'a',type:'additional_tools',role:'assistant',tools:[fn,search]};
  const page = {object:'list',data:[item],first_id:'a',last_id:'a',has_more:false};
  let raw, calls = 0;
  const {client} = fixture({get() {
    calls++;
    return {asResponse:async () => new Response(raw,{headers:{'content-type':'application/json'}})};
  }});
  for (const [bound,ok] of [['1e0',true],['128.0',true],['128.0000000000000001',false],
    ['1.2',false],['0',false],['true',false],['null',false]]) {
    raw = JSON.stringify(page).replace('"bound"',bound).replace('"opaque"','1.0000000000000001');
    const processedIds = ['saved'];
    for (const fetch of [
      () => readResponseInputPage(client,'resp_x',{beta:true,after:processedIds.at(-1)}),
      () => readConversationItemPage(client,'conv_x',{processedIds}),
    ]) {
      if (ok) assert.equal((await fetch()).last_id,'a');
      else await assert.rejects(fetch(),/history/);
    }
    assert.deepEqual(processedIds,['saved']);
  }
  assert.equal(calls,14);
});

test('history preserves exact function constraints before tool handoff', async () => {
  const item = {id:'a',type:'additional_tools',role:'developer',tools:[]};
  let raw;
  const {client} = fixture({get:() => ({asResponse:async () =>
    new Response(raw,{headers:{'content-type':'application/json'}})})});
  for (const keyword of ['minimum','multipleOf','const','enum']) {
    const field = {type:'number',[keyword]:keyword === 'enum' ? ['bound',1] : 'bound'};
    for (const schema of [{type:'object',properties:{score:field}}, {anyOf:[field]},
      {type:'array',items:field}, {$defs:{limit:field},$ref:'#/$defs/limit'}]) {
      for (const name of ['parameters','output_schema']) {
        const fn = {type:'function',name:'q',strict:null,parameters:null,[name]:schema};
        for (const tool of [fn, {type:'namespace',name:'group',description:'folder',tools:[fn]}]) {
          item.tools = [tool];
          raw = JSON.stringify(item).replace('"bound"','0.25000000000000001');
          await assert.rejects(readConversationItem(client,'conv_a','a'), /history/);
          raw = JSON.stringify(item).replace('"bound"','25e-2');
          assert.equal((await readConversationItem(client,'conv_a','a')).id,'a');
        }
      }
    }
  }
});

test('history checks constraints reachable via local schema references', async () => {
  const parameters = {type:'object', properties:{score:{$ref:'#'}},
    definitions:{'a/b~':[{type:'number', minimum:'bound'}]}};
  const tool = {type:'function',name:'q',strict:null,parameters};
  const item = {id:'a',type:'additional_tools',role:'developer',tools:[tool]};
  const {client} = fixture({get:() => ({asResponse:async () =>
    new Response(JSON.stringify(item).replace('"bound"','0.25000000000000001'),
      {headers:{'content-type':'application/json'}})})});
  const page = () => readConversationItem(client,'conv_a','a');
  assert.equal((await page()).id,'a');
  parameters.properties.score.$ref = '#/definitions/a~1b~0/0';
  await assert.rejects(page(), /Inexact function history constraint/);
  parameters.properties.score.$ref = '#/%64efinitions/a~1b~0/0';
  await assert.rejects(page(), /Inexact function history constraint/);
});

test('history keeps file search constraints distinct before retrieval', async () => {
  const item = {id:'a', type:'additional_tools', role:'developer', tools:[]};
  let raw;
  const {client} = fixture({get:() => ({asResponse:async () =>
    new Response(raw,{headers:{'content-type':'application/json'}})})});
  const page = () => readConversationItem(client,'conv_a','a');
  const constraint = {type:'gte',key:'rank',value:'bound'};
  for (const fields of [
    {ranking_options:{score_threshold:'bound'}}, {max_num_results:'bound'},
    {filters:constraint}, {filters:{type:'and',filters:[{...constraint,type:'in',value:['bound']}]}}
  ]) {
    item.tools = [{type:'file_search',vector_store_ids:['vs_a'],...fields}];
    const limit = Object.hasOwn(fields, 'max_num_results');
    raw = JSON.stringify(item).replace('"bound"',limit ? '2.0000000000000001' : '0.70000000000000001');
    await assert.rejects(page(), /history/);
    raw = JSON.stringify(item).replace('"bound"',limit ? '2.0' : '70e-2');
    assert.equal((await page()).id,'a');
  }
});

test('exact file search history is local and preserves only the affected numeric tokens', async () => {
  let raw, calls = 0;
  const {client} = fixture({get:(path,opts) => {
    calls++;
    assert.deepEqual(opts.query,{});
    return {asResponse:async () => new Response(raw,{headers:{'content-type':'application/json'}})};
  }});
  const page = exactFileSearch => readConversationItem(client,'conv_a','a',{exactFileSearch});
  await assert.rejects(page('yes'), /request/);
  assert.equal(calls,0);
  const tool = {type:'file_search',vector_store_ids:['vs_a'],max_num_results:2,
    filters:{type:'or',filters:[{type:'lt',key:'rank',value:'token'},
      {type:'in',key:'rank',value:[0.7,'token','0.7']}]},
    ranking_options:{score_threshold:'token'}};
  const item = {type:'additional_tools',role:'developer',id:'a',tools:[tool]};
  raw = JSON.stringify(item).replaceAll('"token"','0.70000000000000001');
  await assert.rejects(page(false), /Inexact file search history/);
  const saved = await page(true);
  assert.equal(JSON.stringify(saved),raw);
  const filters = saved.tools[0].filters.filters;
  assert.ok(JSON.isRawJSON(filters[0].value));
  assert.equal(filters[1].value[0],0.7);
  assert.equal(filters[1].value[2],'0.7');
  assert.ok(JSON.isRawJSON(saved.tools[0].ranking_options.score_threshold));
  raw = raw.replace('"max_num_results":2','"max_num_results":2.00000000000000001');
  await assert.rejects(page(true), /history/);
  assert.equal(calls,3);
});

test('history member types are route specific', async () => {
  const item = {type:'mcp_call',id:'a',name:'q',arguments:'{}',server_label:'s',error:'text'};
  const page = {object:'list',data:[item],first_id:'a',last_id:'a',has_more:false};
  const {client} = fixture({get:() => ({asResponse:async () => Response.json(page)})});
  assert.deepEqual((await readResponseInputPage(client,'resp_x')).data, [item]);
  await assert.rejects(readConversationItemPage(client,'conv_x'),/history/);
});

test('nested history search numbers follow their own field even in named attributes', async () => {
  const image = {type:'image_result',image_url:'x',source_website_url:'s',image_width:'size',thumbnail_height:null};
  const web = {type:'web_search_call',id:'w',status:'completed',results:[image],
    action:{type:'search',sources:[{type:'url',url:'x'}]}};
  const file = {type:'file_search_call',id:'f',status:'completed',queries:['q'],
    results:[{attributes:{image_width:'attr',type:true},score:'score'}]};
  const page = {object:'list',data:[file,web],first_id:'f',last_id:'w',has_more:false};
  let raw, calls = 0;
  const {client} = fixture({get() {
    calls++;
    return {asResponse:async () => new Response(raw,{headers:{'content-type':'application/json'}})};
  }});
  const include = ['file_search_call.results','web_search_call.results','web_search_call.action.sources'];
  for (const [size,score,attr,ok] of [
    ['-2.0','0.25','1.00000000000000000001',true],['2e0','-5e-324','2.5',true],
    ['3.00000000000000000001','1','0',false],['3.1','1','0',false],
    ['9007199254740992','1','0',false],['-9007199254740992','1','0',false],
    ['0','1e309','0',false],['0','1e-400','0',false],['0','1','1e-400',false],
    ['0','1','"\\ud800"',false],
  ]) {
    raw = JSON.stringify(page).replace('"size"',size).replace('"score":"score"','"score":'+score)
      .replace('"attr"',attr);
    const processedIds = ['saved'];
    const read = readConversationItemPage(client,'conv_x',{processedIds,include});
    if (ok) assert.equal((await read).last_id,'w');
    else await assert.rejects(read,/history/);
    assert.deepEqual(processedIds,['saved']);
  }
  assert.equal(calls,10);
});

test('MCP error numbers must survive the read of a historical page', async () => {
  const error = {type:'mcp_tool_execution_error',content:{retry:['value']}};
  const item = {type:'mcp_call',id:'m',name:'read',server_label:'s',arguments:'{}',status:'failed',error};
  const page = {object:'list',first_id:'m',last_id:'m',has_more:false,data:[item]};
  let raw;
  const {client} = fixture({get:() => ({asResponse:async () =>
    new Response(raw, {headers:{'content-type':'application/json'}})})});
  const processedIds = ['old'];
  for (const token of ['0.50','50e-2','0.50000000000000001','1e-400','1e500','9007199254740993']) {
    raw = JSON.stringify(page).replace('"value"',token);
    const read = readResponseInputPage(client,'resp_x',{processedIds,beta:true});
    if (['0.50','50e-2'].includes(token))
      assert.deepEqual((await read).data[0].error.content.retry,[0.5]);
    else await assert.rejects(read,/history/);
    assert.deepEqual(processedIds,['old']);
  }
});

test('MCP directory constraints keep their value across history projections', async () => {
  const schema = {type:'object',properties:{score:{type:'number',minimum:'value'}}};
  const item = {type:'mcp_list_tools',id:'d',server_label:'s',tools:[{name:'read',input_schema:schema}]};
  const page = {object:'list',first_id:'d',last_id:'d',has_more:false,data:[item]};
  let raw;
  const {client} = fixture({get:() => ({asResponse:async () =>
    new Response(raw, {headers:{'content-type':'application/json'}})})});
  const processedIds = ['old'];
  for (const token of ['0.125','1250e-4','0.12500000000000001']) {
    for (const [data, read] of [
      [item, () => readConversationItem(client,'conv_x','d')],
      [page, () => readConversationItemPage(client,'conv_x',{processedIds})],
      [page, () => readResponseInputPage(client,'resp_x',{processedIds,beta:true})],
    ]) {
      raw = JSON.stringify(data).replace('"value"',token);
      if (token === '0.12500000000000001') await assert.rejects(read(), /MCP history/);
      else {
        const row = await read();
        assert.equal((row.data?.[0] ?? row).tools[0].input_schema.properties.score.minimum,0.125);
      }
      assert.deepEqual(processedIds,['old']);
    }
  }
});

test('history search and interpreter output members must be complete', async () => {
  const include = ['file_search_call.results','web_search_call.results','web_search_call.action.sources',
    'code_interpreter_call.outputs'];
  for (const row of [
    {type:'file_search_call',queries:[1]},
    {type:'file_search_call',queries:[],results:[{},{attributes:{type:[]}}]},
    {type:'web_search_call',action:{type:'search',sources:[{}]}},
    {type:'web_search_call',action:{type:'find_in_page',url:'x'}},
    {type:'web_search_call',results:[{type:'image_result',image_url:'x'}]},
    {type:'code_interpreter_call',code:null,container_id:'c',outputs:[{type:'logs'}]},
  ]) {
    const {client} = fixture({get:() => ({asResponse:async () => Response.json({...row,id:'a',status:'completed'})})});
    await assert.rejects(readConversationItem(client,'conv_x','a',{include}), /history/);
  }
});

test('web search may omit its action without granting access to results', async () => {
  const item = {id:'ws_missing', type:'web_search_call', status:'failed'};
  const page = {object:'list', first_id:item.id, last_id:item.id, has_more:false, data:[item]};
  const include = ['web_search_call.action.sources'];
  const {client} = fixture({get:() => ({asResponse:async () => Response.json(page)})});
  assert.deepEqual(await readConversationItemPage(client, 'conv_x', {include}), page);
  assert.deepEqual(await readResponseInputPage(client, 'resp_x', {beta:true}), page);
  for (const change of [{action:null}, {action:[]}, {action:'search'}, {action:{}},
    {action:{type:'unknown'}}, {results:[]}]) {
    page.data = [{...item, ...change}];
    await assert.rejects(readResponseInputPage(client, 'resp_x', {include}), /history/);
  }
});

test('history checks exact positions, byte values and logprob sign only on typed content', async () => {
  const score = {token:'x',bytes:['octet'],logprob:'prob',top_logprobs:[]};
  const ref = {type:'file_path',file_id:'f',index:'pos'};
  const part = {type:'output_text',annotations:[ref],text:'中🌱',logprobs:[score]};
  const item = {id:'m',type:'message',role:'assistant',status:'completed',content:[part]};
  let raw, calls = 0;
  const {client} = fixture({get() {
    ++calls;
    return {asResponse:async () => new Response(raw, {headers:{'content-type':'application/json'}})};
  }});
  for (const [pos,octet,prob,ok] of [
    ['2.0','9.7e1','-0.1',true], ['3','97','0',false],
    ['1.00000000000000000001','97','0',false],
    ['0','97.00000000000000000001','0',false],
    ['1','97','1e-400',false], ['1','97','-1e-400',false],
    ['1','97','-5e-324',true], ['1','97','-0.0',true],
    ['1','97','-1e309',false], ['1','97','-'+'9'.repeat(400),false],
  ]) {
    raw = JSON.stringify(item).replace('"pos"',pos).replace('"octet"',octet).replace('"prob"',prob);
    const read = readConversationItem(client,'conv_x','m',{include:['message.output_text.logprobs']});
    if (ok) assert.deepEqual((await read).content[0].logprobs[0].bytes,[97]);
    else await assert.rejects(read,/history/);
  }
  const opaque = {index:'pos',logprob:'prob',bytes:['octet'],type:'unknown'};
  raw = JSON.stringify({id:'t',type:'tool_search_call',status:'completed',arguments:opaque,
    call_id:'call_x',execution:'client'}).replace('"pos"','1.0000000000000001')
    .replace('"octet"','97.000000000000001').replace('"prob"','1e-400');
  assert.deepEqual(await readConversationItem(client,'conv_x','t'), JSON.parse(raw));
  assert.equal(calls,11);
});

test('unpaired surrogate escapes cannot enter typed history text', async () => {
  for (const part of [{type:'input_text',text:'\ud800'},
                      {type:'output_text',text:'a\udfff',annotations:[]},
                      {type:'refusal',refusal:'\ud801a'}]) {
    const item = {id:'m',type:'message',role:'assistant',status:'completed',content:[part]};
    const {client} = fixture({get:() => ({asResponse:async () => Response.json(item)})});
    await assert.rejects(readConversationItem(client,'conv_x','m'),/history/);
  }
});

test('invalid nested parts reject the entire page without changing the cursor', async () => {
  const item = {id:'a',type:'message',role:'assistant',status:'completed',content:[{type:'input_text',text:'ok'}]};
  for (const part of [{type:'input_text'}, {type:'refusal',refusal:'no'},
                      {type:'input_text',text:'bad',extra:'field'}, {type:'future'}]) {
    const last = {...item,id:'b',content:[...item.content,part]};
    const page = {object:'list',first_id:'a',last_id:'b',has_more:true,data:[item,last]};
    let calls = 0;
    const {client} = fixture({get() {
      ++calls;
      return {asResponse:async () => Response.json(page)};
    }});
    const processedIds = ['previous'];
    await assert.rejects(readConversationItemPage(client,'conv_parts',{processedIds}),/history/);
    assert.deepEqual(processedIds,['previous']);
    assert.equal(calls,1);
  }
});

test('page selectors do not grant visibility to each other', async () => {
  const fields = [
    ['file_search_call.results', {type:'file_search_call', queries:['q'], results:[]}],
    ['web_search_call.results', {type:'web_search_call', action:{type:'search'}, results:[]}],
    ['web_search_call.action.sources', {type:'web_search_call', action:{type:'search', sources:[]}}],
    ['code_interpreter_call.outputs', {type:'code_interpreter_call', code:null, container_id:'c', outputs:[]}],
    ['computer_call_output.output.image_url', {type:'computer_call_output', call_id:'c',
      output:{type:'computer_screenshot', image_url:'https://example.org/p'}}],
    ['reasoning.encrypted_content', {type:'reasoning', summary:[], encrypted_content:'value'}],
    ['message.output_text.logprobs', {type:'message', role:'assistant',
      content:[{type:'output_text', text:'a', annotations:[],
        logprobs:[{token:'a',bytes:[97],logprob:0,top_logprobs:[]}]}]}],
  ];
  for (const [key, part] of fields) {
    const page = {object:'list', first_id:'B', last_id:'B', has_more:false, data:[{id:'B', status:'completed', ...part}]};
    let calls = 0;
    const {client} = fixture({get() {
      calls++;
      return {asResponse:async () => Response.json(page)};
    }});
    assert.deepEqual(await readResponseInputPage(client, 'resp_x', {include:[key], beta:true}), page);
    const include = fields.map(([k]) => k).filter(k => k !== key);
    await assert.rejects(readConversationItemPage(client, 'conv_x', {include}), /history/);
    assert.equal(calls, 2);
  }
});

test('history selection cannot expand while a request is pending', async () => {
  const include = ['web_search_call.results'], processedIds = ['A'];
  const page = {object:'list', first_id:'B', last_id:'C', has_more:false,
    data:[{id:'B', type:'compaction', encrypted_content:'value'},
      {id:'C', type:'reasoning', summary:[], encrypted_content:'hidden'}]};
  let calls = 0;
  const {client} = fixture({get(path, opts) {
    calls++;
    return {asResponse:async () => {
      include.push('reasoning.encrypted_content');
      assert.deepEqual(opts.query.include, ['web_search_call.results']);
      return Response.json(page);
    }};
  }});
  await assert.rejects(readConversationItemPage(client, 'conv_x', {processedIds, include}), /history reasoning/);
  assert.deepEqual(processedIds, ['A']);
  assert.equal(calls, 1);
});

test('conversation progress is captured before the request, including non-tail IDs', async () => {
  const page = {object:'list', first_id:'tc_B', last_id:'tc_B', has_more:false,
    data:[{id:'tc_B', type:'custom_tool_call', call_id:'c', name:'read', input:'original'}]};
  const signal = new AbortController().signal;
  const processedIds = ['item_Z','item_A'];
  let gets = 0;
  const {client} = fixture({get:(path, options) => {
    gets++;
    assert.equal(path, '/conversations/conv_a/items');
    assert.deepEqual(options.query, {order:'asc', after:'item_A', limit:1, include:['file_search_call.results']});
    assert.equal(options.fetchOptions.redirect, 'error');
    assert.equal(options.maxRetries, 0);
    assert.equal(options.signal, signal);
    return {asResponse:async () => Response.json(page)};
  }});
  const opts = {processedIds, limit:1, order:'asc', include:['file_search_call.results'], signal};
  assert.deepEqual(await readConversationItemPage(client, 'conv_a', opts), page);
  assert.deepEqual(processedIds, ['item_Z','item_A']);
  processedIds.unshift('tc_B');
  const pending = readConversationItemPage(client, 'conv_a', opts);
  processedIds.shift();
  await assert.rejects(pending, /history item/);
  assert.equal(gets, 2);
});

test('conversation progress at the native limit accepts only an actual end', async () => {
  const full = Array.from({length:4096}, (_, i) => String(i));
  const empty = {object:'list', first_id:'', last_id:'', has_more:false, data:[]};
  let page = {...empty, data:[{id:'t', type:'message', content:'hello'}], first_id:'t', last_id:'t'};
  const {client} = fixture({get:() => ({asResponse:async () => Response.json(page)})});
  await assert.rejects(readConversationItemPage(client, 'conv_a', {processedIds:full}), TypeError);
  page.has_more = true;
  await assert.rejects(readConversationItemPage(client, 'conv_a', {processedIds:full.slice(1)}), TypeError);
  page = empty;
  assert.deepEqual(await readConversationItemPage(client, 'conv_a'), empty);
  assert.deepEqual(await readConversationItemPage(client, 'conv_a', {processedIds:full}), empty);
});

test('invalid progress and Responses-only switches never send a conversation request', async () => {
  let gets = 0;
  const {client} = fixture({get:() => { gets++; }});
  for (const processedIds of ['a', ['a','a'], [null], ['a?'], Array(1), Array(4097)])
    await assert.rejects(readConversationItemPage(client, 'conv_a', {processedIds}), TypeError);
  for (const bad of ['conv_', 'resp_a', 'conv_a/items', 'conv_a?beta=true'])
    await assert.rejects(readConversationItemPage(client, bad), TypeError);
  for (const opts of [{after:'a'}, {beta:true}, {multiAgent:true}])
    await assert.rejects(readConversationItemPage(client, 'conv_a', opts), TypeError);
  assert.equal(gets, 0);
});

test('container observations check the original ID using only collection pages', async () => {
  const [newer, older] = ['b', 'a'].map(ch => 'cntr_' + ch.repeat(32));
  const page = (id, more=false, created=10) => ({
    object:'list', first_id:id, last_id:id, has_more:more,
    data:[{object:'container', id, name:'duplicate', created_at:created, last_active_at:created,
      status:id === older ? 'expired' : 'running'}],
  });
  const signal = new AbortController().signal;
  const run = (pages, options={}) => {
    let index = 0;
    const {client} = fixture({get(path, opts) {
      assert.equal(path, '/containers');
      assert.equal(opts.signal, signal);
      assert.equal(opts.maxRetries, 0);
      assert.equal(opts.fetchOptions.redirect, 'error');
      assert.deepEqual(opts.query, {limit:100, order:'desc', ...(index ? {after:newer} : {})});
      assert.ok(index < pages.length);
      return {asResponse:async () => Response.json(pages[index++])};
    }});
    return readContainerVisibility(client, older, {signal, ...options});
  };
  const first = page(newer, true);
  assert.deepEqual(await run([first, page(older)]),
    {id:older, state:'expired', created_at:10, last_active_at:10});
  assert.deepEqual(await run([page(newer)]), {id:older, state:'not_seen'});
  await assert.rejects(run([first], {maxPages:1}), /budget/);
  for (const value of [page(newer, false, 9), page(older, false, 11), {...page(older),last_id:''}])
    await assert.rejects(run([first, value]), /container/i);
  for (const bad of [null, '', older + '/files', older + '\n'])
    await assert.rejects(readContainerVisibility(null, bad), /original/);
});

test('per-request options do not re-enable retries or redirect following', async () => {
  for (const method of ['post', 'PUT', 'PATCH', 'DELETE']) {
    const {client, attempts} = fixture({fetchOptions:{redirect:'follow'}});
    const signal = new AbortController().signal;
    const options = {...opts, method, maxRetries:5, signal,
      fetchOptions:{redirect:'follow', cache:'no-store'}};
    const result = await singleWriteClient(client).request(Promise.resolve(options), 5);
    assert.equal(result, 'answer');
    assert.deepEqual(attempts, [{...options, maxRetries:0,
      fetchOptions:{redirect:'error', cache:'no-store'}}]);
    assert.equal(options.fetchOptions.redirect, 'follow');
    assert.equal(options.maxRetries, 5);
  }
});

test('ordinary and paginated SDK methods share one budget even when preparation is pending', async () => {
  const page = class {};
  const {client, attempts} = fixture({_workloadIdentityAuth:{}, async requestAPIList(type, options) {
    assert.equal(type, page);
    attempts.push(await options);
  }});
  const view = singleWriteClient(client);
  let resolve;
  const first = view.requestAPIList(page, new Promise(ready => { resolve = ready; }));
  await assert.rejects(view.request(opts), /already used/);
  resolve({...opts, __metadata:{keep:true}, fetchOptions:{redirect:'follow'}});
  await first;
  assert.deepEqual(attempts, [{...opts, maxRetries:0, fetchOptions:{redirect:'error'},
    __metadata:{keep:true, workloadIdentityTokenRefreshed:true}}]);
  for (const invalid of [{...opts, method:'GET'}, {...opts, fetchOptions:{method:'GET'}}]) {
    const blocked = singleWriteClient(client);
    await assert.rejects(blocked.requestAPIList(page, invalid), /Expected|Unexpected/);
    await assert.rejects(blocked.requestAPIList(page, opts), /already used/);
  }
  assert.equal(attempts.length, 1);
});

test('plain cancellations and deletions check the original response ID before sending', async () => {
  for (const [method, path] of [['POST', '/responses/cancel'], ['DELETE', '/responses'],
    ['DELETE', '/./responses/msg_other'], ['POST', '/other/../responses/resp_x/cancel'],
    ['POST', '/responses/resp_x/cancel/']]) {
    const {client, attempts} = fixture();
    await assert.rejects(singleWriteClient(client).request({method, path}), /Invalid response ID/);
    assert.equal(attempts.length, 0);
  }
  for (const [method, action] of [['DELETE', ''], ['POST', '/cancel']]) {
    for (const prefix of ['/responses/', '/v1/responses/']) {
      for (const rid of ['', 'resp_', 'msg_other', 'resp_x%2F', 'resp_x/y', 'resp_' + 'a'.repeat(124)]) {
        const {client, attempts} = fixture();
        const once = singleWriteClient(client);
        await assert.rejects(once.request({method, path: prefix + rid + action}), /Invalid response ID/);
        await assert.rejects(once.request({method, path: prefix + 'resp_ok' + action}), /already used/);
        assert.equal(attempts.length, 0);
      }
      for (const rid of ['resp_x', 'resp_' + 'a'.repeat(123)]) {
        const {client, attempts} = fixture();
        await singleWriteClient(client).request({method, path: prefix + rid + action});
        assert.equal(attempts.length, 1);
      }
    }
  }
  const {client, attempts} = fixture();
  await singleWriteClient(client).request({method:'POST', path:'/batches/batch_test/cancel'});
  assert.equal(attempts.length, 1);
});

test('only exact named beta write paths may carry a query', async () => {
  for (const [method, target] of [['POST',''], ['DELETE','/resp_x'],
    ['POST','/compact'], ['POST','/input_tokens'], ['POST','/resp_x/cancel']]) {
    const {client, attempts} = fixture();
    const path = '/responses'+target+'?beta=true';
    await singleWriteClient(client).request({method, path});
    assert.deepEqual(attempts, [{method, path, maxRetries:0, fetchOptions:{redirect:'error'}}]);
  }
  for (const [method, path, query] of [
    ['POST','/responses?beta=true',{beta:'false'}], ['PATCH','/responses?beta=true'],
    ['POST','/responses?beta=false'], ['POST','/responses?beta=true&beta=true'],
    ['POST','/responses?beta=true#'], ['POST','/responses?beta=true\n'],
    ['DELETE','/responses?beta=true'], ['POST','/batches?beta=true'],
    ['POST','/responses/resp_x?beta=true'], ['POST','/responses/resp_%2F/cancel?beta=true']]) {
    const {client, attempts} = fixture();
    await assert.rejects(singleWriteClient(client).request({method, path, query}), /relative SDK/);
    assert.equal(attempts.length, 0);
  }
});

test('a second pending request cannot overtake multipart preparation', async () => {
  const {client, attempts} = fixture();
  const view = singleWriteClient(client);
  let finish;
  const first = view.request(new Promise(resolve => { finish = resolve; }));
  await assert.rejects(view.request(opts), /already used/);
  finish(opts);
  assert.equal(await first, 'answer');
  assert.equal(attempts.length, 1);
});

test('a rejected request consumes the view', async () => {
  const {client, attempts} = fixture();
  const view = singleWriteClient(client);
  await assert.rejects(view.request(Promise.reject(new Error('preparation'))), /preparation/);
  await assert.rejects(view.request(opts), /already used/);
  assert.equal(attempts.length, 0);
});

test('no extra query or fetch overrides at either level', async () => {
  for (const config of [{baseURL:url+'#frag'}, {buildURL:()=>url+'?extra=1'}]) {
    assert.throws(()=>singleWriteClient(fixture(config).client), /Unexpected SDK query/);
  }
  for (const key of ['method','headers','body','signal']) {
    const fetchOptions = {[key]:undefined};
    assert.throws(()=>singleWriteClient(fixture({fetchOptions}).client), /fetch override/);
    const {client, attempts} = fixture();
    await assert.rejects(singleWriteClient(client).request({...opts, fetchOptions}), /fetch override/);
    assert.equal(attempts.length, 0);
  }
});

test('only writes to relative SDK resource paths', async () => {
  const paths = ['https://other.invalid/', '//other.invalid', '/x?a=1', '/x#id', '/x\\y'];
  for (const request of [{method:'get', path:'/files'}, ...paths.map(path=>({...opts, path}))]) {
    const {client, attempts} = fixture();
    await assert.rejects(singleWriteClient(client).request(request), /Expected/);
    assert.equal(attempts.length, 0);
  }
});

test('reject a shared client and refuse to lose the guard on a new copy', () => {
  const shared = {withOptions() { return this; }};
  assert.throws(()=>singleWriteClient(shared), /private SDK/);
  const {client} = fixture();
  const view = singleWriteClient(client);
  assert.throws(()=>view.withOptions({maxRetries:2}), /Configure options/);
  assert.throws(()=>singleWriteClient(view), /Configure options/);
});

const info = {
  header:'Idempotency-Key', lookup_field:'q4t_replay_only', lookup_value:true,
  retention_seconds:86400, replay:'current_resource', match:'same_client_key_target_and_body',
  missing_receipt:'stored_write_outcome_unknown',
};
const capabilities = {batches:{endpoint:'/v1/batches', creation_receipt:info}};
const batch = {input_file_id:'file_'+'a'.repeat(32), endpoint:'/v1/responses', completion_window:'24h'};
const initial = {...batch, id:'batch_'+'b'.repeat(32), object:'batch', created_at:1, expires_at:86401,
  status:'validating', request_counts:{total:0, completed:0, failed:0},
  errors:null, output_file_id:null, error_file_id:null, metadata:null};
const rawBatch = asResponse => recoverBatchWrite(
  fixture({post:()=>({asResponse})}).client, batch, {key:'job', capabilities});
const lookup = reply => rawBatch(async () => Response.json(reply));

function snapshotFixture() {
  const request = {...batch,metadata:{run:'1'},output_expires_after:{anchor:'created_at',seconds:3600}};
  const job = {...initial,metadata:{run:'1'},status:'completed',in_progress_at:2,finalizing_at:3,
    completed_at:4,model:'fixture',request_counts:{total:2,completed:1,failed:1}};
  const files = [['output','_output.jsonl','c'],['error','_errors.jsonl','d']].map(([lane,suffix,c]) => {
    const id = job[lane+'_file_id'] = 'file_'+c.repeat(32);
    return {id,object:'file',status:'processed',purpose:'batch_output',filename:job.id+suffix,
      bytes:17,created_at:3,expires_at:3603};
  });
  return {request,job,files};
}

test('snapshot uses a detached request and one private client for GETs', async () => {
  const {request,job,files} = snapshotFixture();
  const {signal} = new AbortController();
  const replies = [job,...files], calls = [];
  const {client} = fixture({get(path,options) {
    calls.push([path,options]);
    return {asResponse:async () => Response.json(replies.shift())};
  }});
  const pending = readBatchSnapshot(client,request,{batchId:job.id, signal});
  request.metadata.run = '2';
  request.output_expires_after.seconds = 9000;
  assert.deepEqual(await pending,{batch:job,files});
  assert.deepEqual(calls.map(([path])=>path),['/batches/'+job.id,...files.map(f=>'/files/'+f.id)]);
  for (const [,opts] of calls) {
    assert.equal(opts.signal,signal);
    assert.equal(opts.maxRetries,0);
    assert.equal(opts.fetchOptions.redirect,'error');
  }
});

test('snapshot refuses retargeted inputs without transport', async () => {
  const client = {withOptions() { assert.fail('unexpected client'); }};
  await assert.rejects(readBatchSnapshot(client,batch,{batchId:initial.id+'?x'}),TypeError);
  await assert.rejects(readBatchSnapshot(client,{...batch,q4t_replay_only:true},{batchId:initial.id}),TypeError);
});

test('snapshot preserves a capacity failure without reading partial files', async () => {
  const {request,job} = snapshotFixture();
  delete job.completed_at;
  Object.assign(job,{status:'failed',failed_at:4,errors:{object:'list',data:[
    {code:'batch_output_capacity_exceeded',message:'partial',line:2}]}});
  const {client} = fixture({get(path) {
    assert.equal(path,'/batches/'+job.id);
    return {asResponse:async ()=>Response.json(job)};
  }});
  assert.deepEqual(await readBatchSnapshot(client,request,{batchId:job.id}),{batch:job,files:[]});
});

test('snapshot stops at the first bad file without handing off any prefix', async () => {
  const {request,job,files} = snapshotFixture();
  for (const i of [0,1]) {
    for (const change of [{id:files[1-i].id},{expires_at:3604},{status:'deleted'}]) {
      const replies = [job,...files.slice(0,i),{...files[i],...change}];
      const {client} = fixture({get:()=>({asResponse:async () => {
        assert.ok(replies.length);
        return Response.json(replies.shift());
      }})});
      await assert.rejects(readBatchSnapshot(client,request,{batchId:job.id}),TypeError);
      assert.equal(replies.length,0);
    }
  }
});

test('snapshot propagates the second File read error', async () => {
  const {request,job,files} = snapshotFixture();
  const replies = [job,files[0]];
  const {client} = fixture({get:()=>({asResponse:async () => {
    if (!replies.length) throw new Error('lost');
    return Response.json(replies.shift());
  }})});
  await assert.rejects(readBatchSnapshot(client,request,{batchId:job.id}),/lost/);
});

test('inspect raw Batch replies once and keep the non-enumerable SDK request ID', async () => {
  const headers = {'content-type':'application/json', 'x-request-id':'trace'};
  const raw = JSON.stringify(initial);
  const value = await rawBatch(async () => new Response(raw, {headers}));
  assert.equal(value._request_id, 'trace');
  assert.deepEqual(value, initial);
  for (const [status, extra, text] of [
    [206, {}, raw], [200, {'content-length':'1'}, raw], [200, {'content-encoding':'unknown'}, raw],
    [200, {}, '{"\\u0069d":null,' + raw.slice(1)],
    [200, {}, raw.replace('"total":0', '"total":1e-400')],
  ]) {
    let calls = 0;
    await assert.rejects(rawBatch(async () => {
      ++calls;
      return new Response(text, {status, headers:{...headers, ...extra}});
    }), TypeError);
    assert.equal(calls, 1);
  }
});

test('invalid lookup does not create a write view', async () => {
  const client = {withOptions() { assert.fail('opened a write view'); }};
  for (const field in info) {
    const caps = {batches:{...capabilities.batches, creation_receipt:{...info, [field]:null}}};
    await assert.rejects(recoverBatchWrite(client, batch, {key:'job', capabilities:caps}), /unavailable/);
  }
  for (const key of [null,'','a,b','a\n',' ','x'.repeat(256),'例']) {
    await assert.rejects(recoverBatchWrite(client, batch, {key, capabilities}), /Invalid Batch lookup/);
  }
  for (const delta of [{q4t_replay_only:false}, {toJSON:()=>batch}, {input_file_id:'../x'},
    {endpoint:'/batches'}, {completion_window:'1h'}, {metadata:{x:1}}, {metadata:{a:'x'.repeat(513)}},
    {metadata:Object.fromEntries(Array.from({length:17}, (_,i)=>[i,'']))}, {metadata:{'\udfff':'x'}},
    {output_expires_after:null}, ...[true,3599,3600.1,2592001].map(seconds=>({
      output_expires_after:{anchor:'created_at', seconds}}))]) {
    await assert.rejects(recoverBatchWrite(client, {...batch, ...delta}, {key:'job', capabilities}), /Invalid/);
  }
});

test('send a detached snapshot of the original body with the lookup marker', async () => {
  const metadata = {['📋'.repeat(64)]:'📝'.repeat(512)};
  const request = {...batch, metadata, output_expires_after:{anchor:'created_at', seconds:2592000}};
  const signal = new AbortController().signal;
  const key = '!'.repeat(255);
  const {client} = fixture({post(path, options) {
    assert.equal(path, '/batches');
    assert.equal(options.signal, signal);
    assert.deepEqual(options.headers, {'Idempotency-Key':key});
    assert.deepEqual(options.body, {...request, q4t_replay_only:true});
    assert.notEqual(options.body.metadata, metadata);
    assert.notEqual(options.body.output_expires_after, request.output_expires_after);
    return {asResponse:async () => Response.json({...initial, metadata})};
  }});
  assert.deepEqual(await recoverBatchWrite(client, request, {key, capabilities, signal}), {...initial, metadata});
  assert.equal(Object.hasOwn(request, 'q4t_replay_only'), false);
});

test('cancel during finalization and preserve partial capacity failure', async () => {
  const cancelling = {...initial, model:'q4t', in_progress_at:2, request_counts:{total:1, completed:1, failed:0},
    status:'cancelling', finalizing_at:3, cancelling_at:4};
  assert.deepEqual(await lookup(cancelling), cancelling);
  assert.equal((await lookup({...cancelling, status:'finalizing'})).cancelling_at, 4);
  const error = {code:'batch_output_capacity_exceeded', line:1, message:'full'};
  const failed = {...cancelling, status:'failed', failed_at:5, errors:{object:'list', data:[error]}};
  assert.deepEqual(await lookup(failed), failed);
  for (const invalid of [{...initial, model:false}, {...initial, cancelling_at:2},
    {...cancelling, status:'completed', completed_at:5, output_file_id:'file_'+'c'.repeat(32)},
    {...failed, errors:{object:'list', data:[{...error, line:2}]}},
    {...failed, errors:{object:'list', data:[{...error, code:'conflict'}]}}]) {
    await assert.rejects(lookup(invalid), /Inconsistent/);
  }
});

test('response deletion preserves selectors and requires a matching boolean receipt', async () => {
  const good = {id:'resp_one',object:'response.deleted',deleted:true};
  for (const suffix of ['', '?beta=true']) for (const multiAgent of [false,true]) {
    const target = '/v1/responses/resp_one'+suffix;
    const signal = new AbortController().signal;
    const headers = multiAgent ? {'OpenAI-Beta':'responses_multi_agent=v1'} : {};
    let value = good, calls = 0;
    const {client} = fixture({delete(path, options) {
      calls++;
      assert.equal(path, target.slice(3));
      assert.deepEqual(options, {signal, headers});
      return {asResponse:async () => Response.json(value)};
    }});
    assert.deepEqual(await deleteResponseOnce(client, target, {multiAgent, signal}), good);
    for (const bad of [{id:'resp_other'}, {object:'response'}, {error:{}}, {deleted:1}, {deleted:'true'}]) {
      value = {...good,...bad};
      await assert.rejects(deleteResponseOnce(client, target, {multiAgent, signal}), /receipt/);
    }
    assert.equal(calls, 6);
  }
});

test('ambiguous deletion and unrecognized options are blocked before sending', async () => {
  const target = '/v1/responses/resp_x';
  for (const invalid of [null, target+'/cancel', target+'?beta=false', target+'?beta=true&beta=true',
    target+'#frag', target+'\n', target+'a'.repeat(123), target+'%2F', '/v1/responses/msg_x']) {
    await assert.rejects(deleteResponseOnce({}, invalid), /original/);
  }
  for (const config of [{multiAgent:'false'}, {beta:true}, {maxRetries:2}, null, []]) {
    await assert.rejects(deleteResponseOnce({}, target, config), /original/);
  }
});

test('only Responses writes and input pages reject defaults before sending', async () => {
  const pair = ['oPeNaI-bEtA','responses_multi_agent=v1'];
  for (const path of ['/responses','/./responses','/v1/responses','/responses?beta=true','/responses/compact','/responses/input_tokens?beta=true',
    '/responses/resp_x/cancel']) {
    const {client,attempts} = fixture({_options:{defaultHeaders:new Headers([pair])}});
    await assert.rejects(singleWriteClient(client).request({method:'POST',path}), /OpenAI-Beta/);
    await assert.rejects(readResponseInputPage(client,'resp_x',{beta:true}), /OpenAI-Beta/);
    assert.deepEqual(attempts,[]);
  }
  const other = fixture({_options:{defaultHeaders:{'OpenAI-Beta':'assistants=v2'}}});
  assert.equal(await singleWriteClient(other.client).request({method:'POST',path:'/threads'}),'answer');
});

test('operation defaults cannot leak into bare writes or overwrite a key', async () => {
  for (const name of ['IDEMPOTENCY-KEY','x-stainless-Retry-Count']) {
    const pair = [name,'7'];
    for (const defaultHeaders of [[pair], new Map([pair]), Object.fromEntries([pair]),
      new Headers([pair]), {values:new Headers([pair]),nulls:new Set()}]) {
      const {client,attempts} = fixture({_options:{defaultHeaders}});
      const view = singleWriteClient(client);
      await assert.rejects(view.request(opts), /operation headers/);
      await assert.rejects(view.request(opts), /already used/);
      assert.deepEqual(attempts, []);
    }
  }
});

test('caller fetch options cannot replace headers during async request preparation', async () => {
  const shared = {cache:'no-store'};
  const {client} = fixture({fetchOptions:shared});
  const view = singleWriteClient(client);
  const pending = view.request(opts);
  queueMicrotask(() => {
    shared.headers = {'Idempotency-Key':'global', 'X-Stainless-Retry-Count':'7'};
  });
  await pending;
  assert.deepEqual(view.fetchOptions,{cache:'no-store'});
  assert.equal(shared.headers['Idempotency-Key'],'global');
});

test('verify the actual SDK count and operation key after credential resolution', async () => {
  for (const [count,key,late] of [['0','selected',false], ['7','selected',false],
    ['0','other',false], ['0','selected',true]]) {
    const defaultHeaders = {};
    const {client} = fixture({_options:{defaultHeaders}, async buildHeaders() {
      if (late) defaultHeaders['Idempotency-Key'] = 'global';
      return new Headers({'Idempotency-Key':key, 'X-Stainless-Retry-Count':count});
    }});
    const view = singleWriteClient(client);
    await view.request(opts);
    const actual = view.buildHeaders({options:{headers:{'idempotency-key':'selected'}}});
    if (late || count !== '0' || key !== 'selected') await assert.rejects(actual, /operation headers/);
    else assert.equal((await actual).get('idempotency-key'), key);
  }
});

test('a gateway prefix or host named responses is not an API selector', async () => {
  for (const baseURL of ['https://fixture.invalid/responses/v1','https://responses/v1']) {
    const {client} = fixture({baseURL,buildURL:path=>baseURL+path,
      _options:{defaultHeaders:{'OpenAI-Beta':'assistants=v2'}}});
    assert.equal(await singleWriteClient(client).request({method:'POST',path:'/threads'}),'answer');
  }
});

test('default headers cannot silently enable multi-agent deletion', async () => {
  const pair = ['oPeNaI-bEtA','responses_multi_agent=v1'];
  for (const defaultHeaders of [[pair], Object.fromEntries([pair]), new Headers([pair]), new Map([pair]),
    {values:new Headers([pair]), nulls:new Set()}, [pair].values()]) {
    const {client} = fixture({_options:{defaultHeaders}});
    await assert.rejects(deleteResponseOnce(client, '/v1/responses/resp_x'), /OpenAI-Beta/);
  }
});

test('a lost DELETE never triggers another request', async () => {
  const failure = new Error('unknown');
  let calls = 0, reads = 0;
  const {client} = fixture({delete() { calls++; return {asResponse:async () => { throw failure; }}; },
    get() { reads++; }});
  await assert.rejects(deleteResponseOnce(client, '/v1/responses/resp_x'), err => err === failure);
  assert.equal(calls, 1);
  assert.equal(reads, 0);
});

test('first cancel checks the POST path, signal, parent and direct status', async () => {
  for (const [path, object, parent, id, status, state] of [
    ['batches/batch_x','batch',{},'batch_x','finalizing','pending'],
    ['evals/eval_a/runs/evalrun_x','eval.run',{eval_id:'eval_a'},'evalrun_x','canceled','cancelled'],
    ['threads/thread_a/runs/run_x','thread.run',{thread_id:'thread_a'},'run_x','completed','other_terminal'],
    ['vector_stores/vs_x/file_batches/vsfb_a','vector_store.files_batch',
      {vector_store_id:'vs_x'},'vsfb_a','in_progress','pending'],
  ]) {
    const signal = new AbortController().signal;
    const target = '/v1/'+path+'/cancel';
    const headers = parent.thread_id || parent.vector_store_id ? {'OpenAI-Beta':'assistants=v2'} : {};
    const row = {object, id, status, ...parent};
    let value = row, calls = 0;
    const {client} = fixture({post(url, options) {
      calls++;
      assert.equal(url, '/'+path+'/cancel');
      assert.deepEqual(options, {headers, signal});
      return {asResponse:async () => Response.json(value)};
    }});
    assert.deepEqual(await cancelJobOnce(client, target, {signal}), {object,id,status,state});
    value = {...row,id:'other'};
    await assert.rejects(cancelJobOnce(client, target, {signal}), /cancellation resource/);
    value = {...row,status:'queued'};
    await assert.rejects(cancelJobOnce(client, target, {signal}), /cancellation status/);
    assert.equal(calls, 3);
  }
});

test('losing the cancel reply never triggers an implicit read or another write', async () => {
  const failure = new Error('unknown');
  let calls = 0, reads = 0;
  const {client} = fixture({post() { calls++; return {asResponse:async () => { throw failure; }}; },
    get() { reads++; }});
  await assert.rejects(cancelJobOnce(client, '/v1/batches/batch_x/cancel'), err => err === failure);
  assert.equal(calls, 1);
  assert.equal(reads, 0);
});

test('read cancellation state for exactly the original job and parent', async () => {
  for (const [path, object, parent, id, running] of [
    ['batches/batch_x','batch',{},'batch_x','cancelling'],
    ['evals/eval_a/runs/evalrun_x','eval.run',{eval_id:'eval_a'},'evalrun_x','queued'],
    ['threads/thread_a/runs/run_x','thread.run',{thread_id:'thread_a'},'run_x','requires_action'],
    ...['vector_store.file_batch','vector_store.files_batch'].map(name =>
      ['vector_stores/vs_x/file_batches/vsfb_a',name,{vector_store_id:'vs_x'},'vsfb_a','in_progress']),
  ]) {
    const target = '/v1/'+path+'/cancel';
    const cancelled = object === 'eval.run' ? 'canceled' : 'cancelled';
    const wrong = object === 'eval.run' ? 'cancelled' : 'canceled';
    const signal = new AbortController().signal;
    const row = {object, ...parent, id, status:running};
    const lookup = async value => {
      let calls = 0;
      const {client} = fixture({get(url, options) {
        calls++;
        assert.equal(url, '/'+path);
        const headers = parent.thread_id || parent.vector_store_id ? {'OpenAI-Beta':'assistants=v2'} : {};
        assert.deepEqual(options, {headers, signal, maxRetries:0, fetchOptions:{redirect:'error'}});
        return {asResponse:async () => Response.json(value)};
      }});
      try { return await readCancellationStatus(client, target, {signal}); }
      finally { assert.equal(calls, 1); }
    };
    for (const [status, state] of [[running,'pending'],[cancelled,'cancelled'],['completed','other_terminal']]) {
      assert.deepEqual(await lookup({...row,status}), {id,object,status,state});
    }
    for (const bad of [null, [], {...row,status:wrong}, {...row,status:true}, {...row,id:'other'},
      {...row,object:'other'}, ...Object.keys(parent).map(k => ({...row,[k]:'other'}))]) {
      await assert.rejects(lookup(bad), /Unexpected (?:cancellation|status)/);
    }
  }
});

test('reject an ambiguous cancellation path before reading', async () => {
  for (const target of [null, '/v1/batches/batch_x', '/v1/batches/batch_x/cancel?beta=true',
    '/v1/batches/batch_x/cancel\n','/v1/threads/thread_a/runs/run_%2F/cancel',
    '/v1/evals/eval_x/runs/run_x/cancel','/v1/uploads/upload_x/cancel',
    '/v1/batches/batch_'+'a'.repeat(123)+'/cancel','https://example.invalid/v1/batches/batch_x/cancel']) {
    await assert.rejects(readCancellationStatus({}, target), /original/);
    await assert.rejects(cancelJobOnce({}, target), /original/);
  }
  const {client} = fixture({baseURL:url+'?x=1'});
  await assert.rejects(readCancellationStatus(client, '/v1/batches/batch_x/cancel'), /Unexpected SDK query/);
});

test('an interrupted cancellation read stays unknown', async () => {
  let reads = 0;
  const failure = new Error('unknown');
  const {client} = fixture({get() { reads++; return {asResponse:async () => { throw failure; }}; }});
  await assert.rejects(readCancellationStatus(client, '/v1/batches/batch_x/cancel'), err => err === failure);
  assert.equal(reads, 1);
});

test('forward an interrupted lookup without a second attempt', async () => {
  const failure = new Error('outcome unknown');
  let calls = 0;
  const {client} = fixture({post() { ++calls; throw failure; }});
  await assert.rejects(recoverBatchWrite(client, batch, {key:'job', capabilities}), err=>err === failure);
  assert.equal(calls, 1);
});

test('read current activity only and preserve the original search target', async () => {
  const path = '/v1/vector_stores/vs_fixture/search';
  const signal = new AbortController().signal;
  for (const bad of [null, path+'?key=value', path+'\n', path.replace('vs_fixture','vs_'),
    path.replace('vs_fixture','vs_'+'x'.repeat(126)), path.replace('vs_','vs_a%2F'), 'https://invalid'+path])
    await assert.rejects(readVectorActivity(null, bad), /original/);
  const row = {object:'vector_store', id:'vs_fixture', created_at:10, last_active_at:12,
    expires_at:null, status:'completed', name:'unrelated'};
  async function read(value) {
    let count = 0;
    const {client} = fixture({get(url, options) {
      count++;
      assert.equal(url, '/vector_stores/vs_fixture');
      assert.deepEqual(options, {headers:{'OpenAI-Beta':'assistants=v2'}, signal, maxRetries:0,
        fetchOptions:{redirect:'error'}});
      return {asResponse:async () => Response.json(value)};
    }});
    try { return await readVectorActivity(client, path, {signal}); }
    finally { assert.equal(count, 1); }
  }
  for (const days of [null, 1, 365]) {
    if (days) Object.assign(row, {expires_after:{anchor:'last_active_at', days},
      expires_at:12+days*86400, status:'expired'});
    const {id, status, last_active_at, expires_at} = row;
    assert.deepEqual(await read(row), {id, status, last_active_at, expires_at});
  }
  for (const change of [{id:'vs_other'}, {object:'other'}, {status:'queued'}, {expires_after:null},
    {expires_at:3}, {last_active_at:9}, {last_active_at:true}, {expires_after:{days:365}}])
    await assert.rejects(read({...row, ...change}), /Unexpected vector/);
});

test('a lost activity read never repeats the search', async () => {
  let reads = 0;
  const failure = new Error('unknown');
  const {client} = fixture({get() { reads++; return {asResponse:async () => { throw failure; }}; }});
  await assert.rejects(readVectorActivity(client, '/v1/vector_stores/vs_a/search'), err => err === failure);
  assert.equal(reads, 1);
});

const contentId = 'file_'+'a'.repeat(32);
const dataBytes = new Uint8Array([97,98,99,0,255]);
const identity = {expectedBytes:dataBytes.length,sha256:createHash('sha256').update(dataBytes).digest('hex')};
const binaryHeaders = {'content-type':'application/octet-stream'};

test('file reads require original ID, size, digest and explicit payload budget', async () => {
  const client = {withOptions() { assert.fail('unexpected SDK call'); }};
  for (const patch of [{expectedBytes:true},{expectedBytes:-1},{expectedBytes:2**33+1},
    {sha256:'0'.repeat(64)+'\n'},{sha256:'a'.repeat(63)},{expectedBytes:1.2},{sha256:null},
    {sha256:undefined},{sha256:'from_origin'}]) {
    await assert.rejects(verifyFileContent(client,contentId,{...identity,...patch}),TypeError);
    await assert.rejects(readVerifiedFile(client,contentId,{...identity,...patch,maxBytes:5}),TypeError);
  }
  for (const maxBytes of [null,false,-1,4,undefined]) {
    await assert.rejects(readVerifiedFile(client,contentId,{...identity,maxBytes}),TypeError);
  }
  for (const id of [null,'wrong',contentId+'?x',contentId+'/other']) {
    await assert.rejects(verifyFileContent(client,id,identity), TypeError);
  }
});

function fileClient(response) {
  return fixture({files:{content(id,opts) {
    assert.equal(id,contentId);
    assert.equal(opts.headers['Accept-Encoding'],'identity');
    assert.equal(opts.fetchOptions.redirect,'error');
    assert.equal(opts.maxRetries,0);
    return {asResponse:async () => response};
  }}}).client;
}

test('file delivery needs a complete clean stream, including after all declared bytes', async () => {
  for (const bad of [null,'range','coding','length','wrong','long','short','error','chunk']) {
    let stops = 0;
    const headers = new Headers(binaryHeaders);
    if (bad==='coding') headers.set('content-encoding','gzip');
    if (bad==='range') headers.set('content-range','bytes 0-4/5');
    if (bad==='length') headers.set('content-length','5, 5');
    const body = new ReadableStream({
      start(c) {
        if (bad==='chunk') c.enqueue('bytes');
        c.enqueue(bad==='wrong'?new Uint8Array(5):bad==='short'?dataBytes.slice(0,4):dataBytes);
        if (bad==='long') c.enqueue(new Uint8Array([0]));
      },
      pull(c) {
        if (bad==='error') c.error(new Error('after expected bytes'));
        else c.close();
      },
      cancel() { stops++; },
    },{highWaterMark:0});
    const client = fileClient({status:200,headers,body});
    const result = readVerifiedFile(client,contentId,{...identity,maxBytes:5});
    if (bad) await assert.rejects(result,bad==='error'?/after expected bytes/:TypeError);
    else assert.deepEqual(await result,dataBytes);
    assert.equal(body.locked,false);
    assert.equal(stops,['range','coding','length','long','chunk'].includes(bad)?1:0);
  }
});

test('abort while waiting for EOF cancels the reader even after all expected bytes', async () => {
  for (const read of [true,false]) {
    const abort = new AbortController();
    let stops = 0;
    const body = new ReadableStream({
      start(c) { c.enqueue(dataBytes); },
      pull() { abort.abort(); },
      cancel() { stops++; },
    },{highWaterMark:0});
    const client = fileClient({status:200,headers:new Headers(binaryHeaders),body});
    const fn = read?readVerifiedFile:verifyFileContent;
    await assert.rejects(fn(client,contentId,{...identity,maxBytes:5,signal:abort.signal}),{name:'AbortError'});
    assert.equal(stops,1);
    assert.equal(body.locked,false);
  }
});

const uploadSpec = {bytes:3, filename:'资料.txt', mime_type:'text/plain', purpose:'user_data'};
const uploadInfo = {header:'Idempotency-Key', lookup_query:'q4t_replay_only=true',
  retention_seconds:86400, operations:['create','parts'], replay:'current_upload_or_pending_part',
  missing_receipt:'stored_write_outcome_unknown'};
const uploads = {profile:'q4t-uploads-v1', endpoint:'/v1/uploads', create:true, creation_receipt:uploadInfo};
const uploadRow = {id:'upload_'+'a'.repeat(32), object:'upload', bytes:3, filename:'资料.txt',
  purpose:'user_data', created_at:3, expires_at:3603, status:'pending'};
const uploadOpts = {key:'create', capabilities:{uploads}, uploadId:uploadRow.id};

test('completion verification needs an explicit file identity and trusted digest', async () => {
  const api = {withOptions() { assert.fail('unexpected SDK call'); }};
  const options = {...uploadOpts, fileId:null, sha256:identity.sha256};
  for (const change of [{uploadId:null},{fileId:undefined},{fileId:'bad'},{sha256:null},
    {sha256:'from_origin'},{capabilities:{}}]) {
    await assert.rejects(verifyCompletedUpload(api,uploadSpec,{...options,...change}),TypeError);
  }
});

test('verified completion checks known ID and cancellation before a single streamed GET', async () => {
  const digest = createHash('sha256').update('abc').digest('hex');
  const file = {id:contentId,object:'file',created_at:4,filename:uploadSpec.filename,
    bytes:3,purpose:'user_data',status:'processed'};
  const row = {...uploadRow,status:'completed',file};
  for (const fault of ['known','unknown','changed','abort','reversed']) {
    const abort = new AbortController();
    const opts = {...uploadOpts,fileId:fault === 'unknown' ? null : contentId,sha256:digest,signal:abort.signal};
    let downloads = 0;
    const {client} = fixture({
      post:() => ({asResponse:async () => {
        if (fault === 'abort') abort.abort();
        return Response.json(fault === 'changed' ? {...row,file:{...file,id:'file_'+'b'.repeat(32)}} : row);
      }}),
      files:{content(id) {
        downloads++;
        assert.equal(id,contentId);
        return {asResponse:async () => new Response(fault === 'reversed' ? 'bca' : 'abc',
          {headers:binaryHeaders})};
      }},
    });
    const result = verifyCompletedUpload(client,uploadSpec,opts);
    opts.fileId = null;
    if (fault === 'changed') await assert.rejects(result,/unconfirmed/);
    else if (fault === 'abort') await assert.rejects(result,{name:'AbortError'});
    else if (fault === 'reversed') await assert.rejects(result,/SHA-256/);
    else assert.deepEqual(await result,{upload:row,content:{file_id:file.id,bytes:3,sha256:digest}});
    assert.equal(downloads,Number(!['changed','abort'].includes(fault)));
  }
});

const createService = {...uploads, max_bytes:3, expires_seconds:3600};
const createOpts = {key:'first',capabilities:{uploads:createService}};

test('upload creation requires exact original fields, limits, and a separate key', async () => {
  const client = {withOptions() { assert.fail('unexpected SDK call'); }};
  for (const changes of [{max_bytes:2},{max_bytes:true},{expires_seconds:3601},{creation_receipt:null}]) {
    await assert.rejects(createUploadOnce(client, uploadSpec, {...createOpts,
      capabilities:{uploads:{...createService,...changes}}}), TypeError);
  }
  for (const key of ['',undefined,'a b','a,b']) {
    await assert.rejects(createUploadOnce(client, uploadSpec, {...createOpts,key}), TypeError);
  }
  for (const body of [{bytes:true},{bytes:3.2},{q4t_replay_only:true},{expires_after:null}]) {
    await assert.rejects(createUploadOnce(client, {...uploadSpec,...body}, createOpts), TypeError);
  }
});

test('createUploadOnce takes a snapshot and requires a pending session', async () => {
  const signal = new AbortController().signal;
  const expiry = {anchor:'created_at',seconds:3600};
  const spec = {...uploadSpec,expires_after:{...expiry}};
  for (const changes of [{},{bytes:2},{filename:'other'},{expires_at:3604},
    {status:'expired'},{status:'cancelled'},{file:null}]) {
    let calls = 0;
    const {client} = fixture({uploads:{create(body,options) {
      calls++;
      assert.deepEqual(options,{headers:{'Idempotency-Key':'first'},signal});
      return {asResponse:async () => {
        await Promise.resolve();
        assert.deepEqual(body,{...uploadSpec,expires_after:expiry});
        return Response.json({...uploadRow,...changes});
      }};
    }}});
    spec.expires_after.seconds = 3600;
    const pending = createUploadOnce(client,spec,{...createOpts,signal});
    spec.expires_after.seconds++;
    if (Object.keys(changes).length) await assert.rejects(pending,TypeError);
    else assert.deepEqual(await pending,uploadRow);
    assert.equal(calls,1);
  }
});

test('the completed file must predate the Upload expiry on explicit lookup too', async () => {
  for (const time of [3602,3603,3604]) {
    const file = {id:'file_'+'b'.repeat(32),object:'file',created_at:time,filename:uploadSpec.filename,
      bytes:3,purpose:'user_data',status:'processed'};
    const row = {...uploadRow,status:'completed',file};
    const {client} = fixture({post:() => ({asResponse:async () => Response.json(row)})});
    const result = recoverUploadWrite(client,uploadSpec,uploadOpts);
    if (time < 3603) assert.deepEqual(await result,row);
    else await assert.rejects(result,TypeError);
  }
});

const multipartCaps = {uploads:{...uploads, parts:true,max_part_bytes:4},
  files:{profile:'q4t-files-v1',endpoint:'/v1/files',create:true,multipart:true,max_file_bytes:4,
    creation_receipt:{header:'Idempotency-Key',lookup_query:'q4t_replay_only=true',retention_seconds:86400,
      match:'same_client_key_metadata_and_file_bytes',missing_receipt:'stored_write_outcome_unknown'}}};
const fileSource = {data:new Uint8Array([97,0,98]),filename:'资料.txt',mime_type:'text/plain',purpose:'user_data'};
const fileOptions = {capabilities:multipartCaps,key:'f'};

test('multipart guards reject unverifiable originals and missing receipt capability before a call', async () => {
  const api = {withOptions() { assert.fail('unexpected SDK call'); }};
  for (const override of [{data:[]},{bytes:3},{data:new Uint8Array(5)},{mime_type:'text/PLAIN'},
    {filename:'dir/answer.txt'}, {filename:'目录/测试.txt'}, {filename:'a"b'},{mime_type:'text/plain\nBad: field'},{purpose:'batch'},{expires_after:null}]) {
    const request = {...fileSource,...override};
    await assert.rejects(createFileOnce(api,request,fileOptions), TypeError);
    await assert.rejects(recoverFileWrite(api,request,fileOptions), TypeError);
  }
  for (const options of [{capabilities:{}},{key:'a,b'},{key:''}]) {
    await assert.rejects(recoverFileWrite(api,fileSource,{...fileOptions,...options}), TypeError);
    await assert.rejects(addUploadPartOnce(api,fileSource.data,
      {...fileOptions,uploadId:uploadRow.id,...options}), TypeError);
  }
  await assert.rejects(recoverUploadPart(api,fileSource.data,{...fileOptions,uploadId:'wrong'}),TypeError);
});

test('multipart file lookup requires the original key, selector, bytes and file metadata', async () => {
  const output = {object:'file',id:'file_'+'b'.repeat(32),filename:fileSource.filename,
    purpose:'user_data',status:'processed',created_at:12,bytes:3};
  for (const stripped of [false,true]) {
    let calls = 0;
    const data = new Uint8Array(fileSource.data);
    let sdk;
    const api = fixture({
      buildRequest:async () => ({url:url+'/files'+(stripped?'':'?q4t_replay_only=true'),
        req:{method:'post',headers:new Headers({'Idempotency-Key':'f'}),body:new FormData()}}),
      get files() {
        return {create({file},options) {
          assert.equal(options.headers['Idempotency-Key'],'f');
          assert.deepEqual(options.query,{q4t_replay_only:'true'});
          return {asResponse:async () => {
            await sdk.buildRequest();
            assert.deepEqual(new Uint8Array(await file.arrayBuffer()),fileSource.data);
            calls++;
            return Response.json(output);
          }};
        }};
      }
    });
    const client = {withOptions(options) { return sdk = api.client.withOptions(options); }};
    const result = recoverFileWrite(client,{...fileSource,data},{...fileOptions,fileId:output.id});
    data.fill(9);
    if (stripped) await assert.rejects(result,/multipart request/);
    else assert.deepEqual(await result,output);
    assert.equal(calls,stripped?0:1);
  }
});

test('each multipart part lookup checks its own upload and known id', async () => {
  const partId = 'part_'+'d'.repeat(32);
  const row = {id:partId,object:'upload.part',created_at:8,upload_id:uploadRow.id};
  const options = {...fileOptions,uploadId:uploadRow.id,partId};
  let calls = 0;
  for (const delta of [{},{id:'part_'+'b'.repeat(32)},{upload_id:'upload_'+'e'.repeat(32)}]) {
    const {client} = fixture({buildRequest:async () => {},uploads:{parts:{
      create(id,body,opts) {
        calls++;
        assert.equal(id,uploadRow.id);
        assert.equal(body.data.size,3);
        assert.deepEqual(opts.query,{q4t_replay_only:'true'});
        return {asResponse:async () => Response.json({...row,...delta})};
      }}}});
    const call = recoverUploadPart(client,fileSource.data,options);
    if (Object.keys(delta).length) await assert.rejects(call,TypeError);
    else assert.deepEqual(await call,row);
  }
  assert.equal(calls,3);
});

test('initial completion snapshots ordered parts and verifies the file', async () => {
  const uploadId = uploadRow.id;
  const parts = ['part_'+'b'.repeat(32),'part_'+'a'.repeat(32),'part_'+'b'.repeat(32)];
  const completion = {part_ids:[...parts], md5:'Ab'.repeat(16)};
  const file = {object:'file', id:'file_'+'a'.repeat(32),bytes:3,created_at:4,status:'processed',
    filename:'资料.txt',purpose:'user_data'};
  const value = {...uploadRow,status:'completed',file};
  let calls = 0;
  const {client} = fixture({post(path, options) {
    calls++;
    assert.equal(path, '/uploads/'+uploadId+'/complete');
    return {asResponse:async () => {
      await Promise.resolve();
      assert.deepEqual(options.body, {part_ids:parts,md5:'Ab'.repeat(16)});
      return Response.json(value);
    }};
  }});
  const pending = completeUploadOnce(client, uploadSpec, {uploadId, completion});
  completion.part_ids.pop();
  assert.deepEqual(await pending, value);
  assert.equal(calls, 1);
});

test('invalid part list or digest never enters the write client', async () => {
  const part = 'part_'+'a'.repeat(32);
  for (const completion of [null,{}, {part_ids:[]}, {part_ids:[part,null]}, {part_ids:Array(1)},
    {part_ids:Array(8193).fill(part)}, {part_ids:[part],md5:null}, {part_ids:[part],md5:'a'.repeat(31)},
    {part_ids:[part], q4t_replay_only:true}]) {
    await assert.rejects(completeUploadOnce({}, uploadSpec, {uploadId:uploadRow.id, completion}), /Upload/);
  }
});

test('Upload cancellation never converts expiry or pending work into cancellation', async () => {
  let calls = 0;
  for (const status of ['expired','cancelled','pending']) {
    const value = {...uploadRow,status};
    const {client} = fixture({post(path, options) {
      calls++;
      assert.equal(path,'/uploads/'+value.id+'/cancel');
      assert.equal(options.body, undefined);
      return {asResponse:async () => Response.json(value)};
    }});
    const task = cancelUploadOnce(client, uploadSpec, {uploadId:value.id});
    if (status === 'pending') await assert.rejects(task, /cancellation/);
    else assert.deepEqual(await task, value);
  }
  assert.equal(calls, 3);
});

test('ChatKit cancellation binds grant and expiry and omits client secrets', async () => {
  const row = {id:'cksess_a',object:'chatkit.session',expires_at:31,status:'cancelled'};
  let value = row;
  const {client} = fixture({post(path, options) {
    assert.equal(path,'/chatkit/sessions/cksess_a/cancel');
    assert.equal(options.headers['OpenAI-Beta'], 'chatkit_beta=v1');
    assert.equal(options.body,undefined);
    return {asResponse:async () => Response.json({...value,user:'private',client_secret:'redacted'})};
  }});
  const send = () => cancelChatKitSessionOnce(client, row.id, {expiresAt:31});
  assert.deepEqual(await send(), row);
  value = {...row,status:'expired'};
  assert.deepEqual(await send(), value);
  for (const wrong of [{id:'cksess_b'}, {expires_at:32}, {status:'active'}, {status:'canceled'}]) {
    value = {...row,...wrong};
    await assert.rejects(send(), /cancellation/);
  }
});

test('check the Upload arguments before acquiring a write view', async () => {
  const client = {withOptions() { assert.fail('opened a write view'); }};
  for (const k of Object.keys(uploadInfo)) {
    const capabilities = {uploads:{...uploads, creation_receipt:{...uploadInfo, [k]:null}}};
    await assert.rejects(recoverUploadWrite(client, uploadSpec, {...uploadOpts, capabilities}), /unavailable/);
  }
  for (const delta of [{uploadId:undefined},{uploadId:'upload_A'},{key:'a,b'},{capabilities:{}}]) {
    await assert.rejects(recoverUploadWrite(client, uploadSpec, {...uploadOpts, ...delta}), TypeError);
  }
  for (const delta of [{bytes:true},{bytes:2**33+1},{filename:'例'.repeat(342)},{mime_type:'\0'},
    {purpose:'batch'},{q4t_replay_only:false},{toJSON:()=>uploadSpec},{expires_after:null},
    {expires_after:{anchor:'created_at',seconds:3600,toJSON:()=>undefined}}]) {
    await assert.rejects(recoverUploadWrite(client, {...uploadSpec, ...delta}, uploadOpts), TypeError);
  }
});

test('bind the Upload to the known ID and check the raw byte count', async () => {
  for (const raw of [JSON.stringify({...uploadRow,id:'upload_'+'b'.repeat(32)}),
    JSON.stringify({...uploadRow,status:'completed'}), JSON.stringify({...uploadRow,file:null}),
    JSON.stringify(uploadRow).replace('"bytes":3', '"bytes":3.00000000000000001'),
    JSON.stringify(uploadRow).replace('"bytes":3', '"bytes":4,"by\\u0074es":3')]) {
    const {client} = fixture({post:()=>({asResponse:async () =>
      new Response(raw, {headers:{'content-type':'application/json'}})})});
    await assert.rejects(recoverUploadWrite(client, uploadSpec, uploadOpts), TypeError);
  }
});

test('complete against a detached expiry relative to the new file', async () => {
  const request = {...uploadSpec,expires_after:{anchor:'created_at',seconds:3600}};
  const signal = new AbortController().signal;
  const file = {id:'file_'+'b'.repeat(32), object:'file', created_at:7, status:'processed',
    bytes:3, filename:'资料.txt', purpose:'user_data', expires_at:3607};
  const completed = {...uploadRow,status:'completed',file};
  const {client} = fixture({post(path, options) {
    assert.equal(path, '/uploads');
    assert.equal(options.signal, signal);
    assert.deepEqual(options.headers, {'Idempotency-Key':'create'});
    assert.deepEqual(options.body, {...request, q4t_replay_only:true});
    request.expires_after.seconds = 3900;
    return {asResponse:async () => Response.json(completed)};
  }});
  assert.deepEqual(await recoverUploadWrite(client, request, {...uploadOpts,signal}), completed);
  assert.equal(Object.hasOwn(request, 'q4t_replay_only'), false);
  await assert.rejects(recoverUploadWrite(client, request, {...uploadOpts,signal}), /receipt/);
});
