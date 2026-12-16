import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { createInterface } from 'node:readline';

const pkg = process.argv[2];
const { default: OpenAI } = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const version = JSON.parse(readFileSync(resolve(pkg, 'package.json'))).version;
const lines = createInterface({input: process.stdin})[Symbol.asyncIterator]();
async function read() { return JSON.parse((await lines.next()).value); }
const cases = await read(), outcomes = [];
const sdk = new OpenAI({maxRetries:0, apiKey:'fixture', baseURL:'https://q4t.invalid/v1',
  fetch:async (url, options) => {
    const req = new URL(url);
    const h = new Headers(options.headers);
    assert.equal(req.origin, 'https://q4t.invalid');
    assert.equal(req.search, '');
    assert.equal(h.get('authorization'), 'Bearer fixture');
    console.log(JSON.stringify({method: options.method, path:req.pathname,
      retry:h.get('x-stainless-retry-count'), key:h.get('idempotency-key'),
      body:options.body || ''}));
    const row = await read();
    if (row.lost) throw new TypeError('Response lost after commit');
    return new Response(row.body, {status: row.status, headers:row.headers});
  }});
for (const {id,name,metadata,items,key,lookup} of cases) {
  try {
    let r;
    const options = {headers: {'Idempotency-Key':key}};
    const flag = lookup ? {q4t_replay_only:true} : {};
    if (name==='create') r = await sdk.conversations.create({metadata,...flag}, options);
    else if (name==='append') r = await sdk.conversations.items.create(id,{items,...flag}, options);
    else if (name==='read') r = await sdk.conversations.retrieve(id);
    else r = await (name==='chat'? sdk.chat.completions : sdk.conversations).update(id,{metadata,...flag}, options);
    outcomes.push({status:200, id:name==='append'? r.data[0].id : r.id});
  } catch (exc) {
    if (exc.name === "APIConnectionError" || exc instanceof OpenAI.APIConnectionError) {
      outcomes.push({lost:true});
      continue;
    }
    if (!exc.status) throw exc;
    outcomes.push({status:exc.status, code:exc.code});
  }
}
console.log(JSON.stringify({sdk:'node-' + version, outcomes}));
