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
