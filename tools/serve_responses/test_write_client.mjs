import assert from 'node:assert/strict';
import test from 'node:test';
import {singleWriteClient} from './write_client.mjs';

const url = 'https://q4t.invalid/v1';
const opts = {method:'post', path:'/containers'};
function fixture(overrides = {}) {
  const attempts = [];
  const client = {
    withOptions(options) {
      assert.deepEqual(options, {maxRetries:0});
      return {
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
