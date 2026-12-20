import assert from 'node:assert/strict';
import test from 'node:test';
import {prepareVectorSearch, ResponseStreamProtocolError} from './stream_client.mjs';
import {searchVectorStoreOnce} from './vector_search.mjs';

const hit = {file_id:'file_a', filename:'notes', score:0.5, attributes:null, content:[{type:'text',text:'Evidence'}]};
const page = (data, extra = {}) => JSON.stringify({object:'vector_store.search_results.page',
  search_query:['project'], data, has_more:false, next_page:null, ...extra});
const fixture = (post) => ({withOptions(options) {
  assert.deepEqual(options,{maxRetries:0});
  return {baseURL:'https://local.invalid/v1', buildURL:() => 'https://local.invalid/v1', request() {}, post};
}});

test('one raw POST with original store and signal and no iterator', async () => {
  let calls = 0;
  const raw = page([hit,{...hit,score:0.4}]);
  const signal = new AbortController().signal;
  const client = fixture((path, options) => {
    calls++;
    assert.equal(path, '/vector_stores/vs_a/search');
    assert.deepEqual(options,{body:{query:['project']}, signal});
    return {asResponse: async () => Response.json(JSON.parse(raw))};
  });
  assert.deepEqual(await searchVectorStoreOnce(client,'vs_a',{query:['project']},{signal}),JSON.parse(raw));
  assert.equal(calls,1);
});

test('invalid plan or ID never creates a request', async () => {
  for (const bad of [{query:''},{query:Array(17).fill('x')},{query:'中'.repeat(21846)},{query:['x',null]},
    {max_num_results:51},{rewrite_query:null},{filters:{key:'n'}},{ranking_options:{score_threshold:true}},
    {ranking_options:{ranker:'other'}},{after:'x'}]) {
    await assert.rejects(searchVectorStoreOnce({},'vs_a',{query:'x',...bad}),ResponseStreamProtocolError);
  }
  for (const id of ['vs_', 'vs_a?beta=true', 'vs_a/search', 'vs_'+'a'.repeat(126), 'vs_x\n']) {
    await assert.rejects(searchVectorStoreOnce({},id,{query:'x'}),/store ID/);
  }
});

test('a lost POST never polls and a partial page is never delivered', async () => {
  const failure = new Error('unknown');
  let count = 0;
  const client = fixture(() => ({asResponse:async () => {
    if (++count === 1) throw failure;
    return Response.json(JSON.parse(page([hit],{has_more:true})));
  }}));
  await assert.rejects(searchVectorStoreOnce(client,'vs_x',{query:'project'}), e => e === failure);
  await assert.rejects(searchVectorStoreOnce(client,'vs_x',{query:'project'}),ResponseStreamProtocolError);
  assert.equal(count,2);
});

test('freeze query and filter before dispatch', () => {
  const request = {query:['project'],filters:{type:'in',key:'revision',value:[628]}};
  const read = prepareVectorSearch(request);
  request.filters.value[0] = 999;
  request.query[0] = 'other';
  read(page([{...hit,attributes:{revision:628}}]));
  for (const bad of [page([hit]),page([{...hit,attributes:{revision:999}}]),page([{...hit,attributes:{revision:true}}]),
    page([],{search_query:['other']}),page([],{next_page:'x'}),page([],{has_more:0})]) {
    assert.throws(() => read(bad), ResponseStreamProtocolError);
  }
});

test('native score spellings and exact attributes use separate comparisons', () => {
  const read = prepareVectorSearch({query:'project',ranking_options:{score_threshold:0.4}});
  const raw = page([{...hit,score:0.4,attributes:{score:0.4}}]);
  read(raw.replace('0.4','0.40000000000000002'));
  for (const bad of [raw.replaceAll('0.4','0.40000000000000002'), raw.replace('0.4','0.39999999999999999'),
    page([{...hit,score:true}]),page([{...hit,score:0}]),page([{...hit,score:0.4},hit]),
    page([{...hit,file_id:'file_b'},hit]),page([{...hit,attributes:{n:1}},{...hit,attributes:{n:true}}])]) {
    assert.throws(() => read(bad),ResponseStreamProtocolError);
  }
});

test('rewrite count and aggregate query byte budget', () => {
  const read = prepareVectorSearch({query:['a','b'],rewrite_query:true});
  read(page([],{search_query:['b','a']}));
  for (const query of [['a'],['a',''],['a','x'.repeat(65536)]]) {
    assert.throws(() => read(page([],{search_query:query})), ResponseStreamProtocolError);
  }
  const query = ['x'.repeat(65535),'a'];
  prepareVectorSearch({query})(page([],{search_query:query}));
});
