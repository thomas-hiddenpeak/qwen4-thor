import assert from 'node:assert/strict';
import test from 'node:test';
import {iterFilePages} from './files_client.mjs';

test('no injected Files selectors or Fetch request overrides', async () => {
  for (const config of [{baseURL:'https://q4t.invalid/v1#x'},
    {buildURL: () => 'https://q4t.invalid/v1/files?purpose=evals'},
    ...['method', 'headers', 'body', 'signal'].map(key => ({fetchOptions:{[key]:undefined}}))]) {
    const client = {withOptions: () => ({
      ...config, files:{list: () => assert.fail('Unexpected transport call')},
    })};
    await assert.rejects(iterFilePages(client).next(), /Unexpected SDK override/);
  }
});

test('Files page keeps its original filter when defaults change', async () => {
  const defaults = {};
  const fields = {'x-scope':['first']};
  const fetchOptions = {};
  const client = {fetchOptions,_options:{defaultQuery:defaults,defaultHeaders:fields},withOptions() {
    const view = {...this};
    view.files = {list:query => ({asResponse:async () => {
      await Promise.resolve();
      assert.deepEqual(view.fetchOptions,{});
      assert.deepEqual(view._options.defaultHeaders,{'x-scope':['first']});
      assert.deepEqual({...view._options.defaultQuery,...query},{limit:2,order:'desc'});
      throw new Error('lost');
    }})};
    return view;
  }};
  const pending = iterFilePages(client,{limit:2}).next();
  fetchOptions.method = 'HEAD';
  fields['x-scope'][0] = 'other';
  defaults.purpose = 'evals';
  await assert.rejects(pending,/lost/);
  assert.deepEqual(client.fetchOptions,{method:'HEAD'});
  assert.deepEqual(client._options.defaultQuery,{purpose:'evals'});
});

test('do not install a Files reader on the caller itself', async () => {
  const client = {withOptions() { return this; }};
  await assert.rejects(iterFilePages(client).next(), /private SDK copy/);
  assert.equal(Object.hasOwn(client,'fetchOptions'),false);
});

test('explicit filter and cursor use one GET without following redirects', async () => {
  const {signal} = new AbortController();
  const query = {order:'asc', limit:2, purpose:'evals', after:'file_1'};
  let calls = 0;
  const redirect = new TypeError('redirect');
  const client = {withOptions(options) {
    assert.deepEqual(options, {maxRetries:0});
    return {fetchOptions:{redirect:'follow'}, files:{list(actual, opts) {
      assert.deepEqual(actual, query);
      assert.deepEqual(opts, {maxRetries:0, signal, fetchOptions:{redirect:'error'}});
      ++calls;
      return {asResponse: async () => { throw redirect; }};
    }}};
  }};
  await assert.rejects(iterFilePages(client, {...query, signal}).next(), e => e === redirect);
  assert.equal(calls,1);
});

test('workload identity uses its own retry budget on every page', async () => {
  const options = [];
  const reader = {_workloadIdentityAuth:{}, files:{list(query, opts) {
    options.push(opts);
    const id = 'file_'+options.length;
    return {asResponse:async () => Response.json({
      object:'list', data:[{object:'file', id, purpose:'user_data', created_at:options.length}],
      first_id:id, last_id:id, has_more:options.length === 1,
    })};
  }}};
  const client = {withOptions:()=>reader};
  const seen = [];
  for await (const page of iterFilePages(client, {order:'asc'})) seen.push(page.last_id);
  assert.deepEqual(seen, ['file_1','file_2']);
  assert.equal(options.length, 2);
  for (const opts of options) {
    assert.equal(opts.maxRetries, 0);
    assert.deepEqual(opts.__metadata, {workloadIdentityTokenRefreshed:true});
    assert.equal(opts.fetchOptions.redirect, 'error');
  }
  assert.notEqual(options[0].__metadata, options[1].__metadata);
});

test('timestamp precision is verified before delivering the next Files cursor', async () => {
  function page(token) {
    const data = [{object:'file',id:'file_b',purpose:'user_data',created_at:'TOKEN'}];
    const raw = JSON.stringify({object:'list',data,first_id:'file_b',last_id:'file_b',has_more:true});
    const client = {withOptions:()=>({files:{list:()=>({asResponse:async () =>
      new Response(raw.replace('"TOKEN"',token), {headers:{'content-type':'application/json'}})})}})};
    return iterFilePages(client, {after:'file_a'}).next();
  }
  for (const raw of ['0e-400','20e-1','1797508564.00','9007199254740991.0']) {
    const result = (await page(raw)).value;
    assert.equal(result.data[0].created_at, Number(raw));
  }
  for (const raw of ['1e-400','-1e-400','1797508564.000000001','9007199254740990.9',
    '9007199254740992','"2"','true','null','1.5','-1']) {
    await assert.rejects(page(raw), TypeError);
  }
});
