import {loadSdk} from '../../tools/serve_protocol/sdk.mjs';

let input = '';
for await (const bytes of process.stdin) input += bytes;
const config = JSON.parse(input);
const {OpenAI, version} = loadSdk(config.sdk, config.version);
const captures = [];
const root = new URL(config.base);
const request = async (url, init) => {
  const target = new URL(url.url ?? url);
  if (target.origin !== root.origin || !target.pathname.startsWith('/v1/')) {
    throw new Error('unexpected request destination');
  }
  const response = await fetch(url, init);
  const row = {method: init?.method ?? url.method ?? 'GET', path: target.pathname, query: target.search.slice(1),
    status: response.status, request_id: response.headers.get('x-request-id'),
    content_type: (response.headers.get('content-type') ?? '').split(';')[0]};
  if (!response.ok) row.error = (await response.clone().json()).error;
  captures.push(row);
  return response;
};
const client = new OpenAI({apiKey: config.key, baseURL: config.base,
  maxRetries: 0, timeout: 45000, fetch: request});
const outcomes = [];
for (const test of config.cases) {
  const create = body => test.api === 'chat'
    ? client.chat.completions.create(body)
    : client.responses.create(body);
  if (test.name === 'chat_stream') {
    let text = '';
    let chunks = 0;
    const ids = new Set();
    const finish = [];
    for await (const chunk of await create(test.body)) {
      chunks++;
      ids.add(chunk.id);
      for (const choice of chunk.choices) {
        if (choice.delta.content) text += choice.delta.content;
        if (choice.finish_reason != null) finish.push(choice.finish_reason);
      }
    }
    outcomes.push({name: test.name, text, finish, ids: [...ids].sort(), chunks});
    continue;
  }
  try {
    await create(test.body);
  } catch (err) {
    if (typeof err.status !== 'number') throw err;
    outcomes.push({name: test.name, kind: err.constructor.name, status: err.status,
      code: err.code, type: err.type, param: err.param, request_id: err.requestID});
    continue;
  }
  throw new Error('invalid request was accepted: ' + test.name);
}
console.log(JSON.stringify({language: 'node', version, captures, outcomes}));
