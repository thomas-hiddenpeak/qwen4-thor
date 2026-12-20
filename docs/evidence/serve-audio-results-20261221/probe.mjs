import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [source, pkg] = process.argv.slice(2);
const {default: OpenAI, toFile} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const audio = await import(pathToFileURL(resolve(source, '../serve_audio/client.mjs')));
const calls = {speech:audio.createSpeech, transcriptions:audio.createTranscription, translations:audio.createTranslation};
const {rows:cases,audio:encoded} = JSON.parse(readFileSync(0, 'utf8')), rows = {};
const wav = Buffer.from(encoded,'base64');
for (const mode of ['key','workload']) {
  const auth = mode === 'key' ? {apiKey:'fixture'} : {workloadIdentity:{
    identityProviderId:'fixture', serviceAccountId:'fixture',
    provider:{tokenType:'jwt', getToken:async ()=>'fixture'}}};
  const trace = [];
  let row, lost;
  const client = new OpenAI({...auth, baseURL:'https://q4t.invalid/gateway/v1', maxRetries:2,
    fetch:async (url, options) => {
      if (url === 'data:,') return fetch(url,options);
      const u = new URL(url);
      if (u.pathname === '/oauth/token') return Response.json({access_token:'fixture',expires_in:3600});
      const h = new Headers(options.headers);
      assert.equal(u.origin, 'https://q4t.invalid');
      assert.equal(h.get('authorization'), 'Bearer fixture');
      assert.equal(options.redirect, 'error');
      trace.push([options.method, u.pathname, [...u.searchParams].sort(), h.get('x-stainless-retry-count'), h.get('openai-beta')]);
      assert.ok(!h.has('idempotency-key'));
      if (row.route === 'speech') assert.deepEqual(JSON.parse(options.body),row.request);
      else {
        const form = await new Request(url,options).formData();
        const fields = Object.entries(row.request).map(([key,value]) =>
          Array.isArray(value) ? [key+'[]',value] : [key,[String(value)]]);
        assert.deepEqual([...form.keys()].sort(),[...fields.map(([key])=>key),'file'].sort());
        for (const [key,value] of fields) assert.deepEqual(form.getAll(key),value);
        const file = form.get('file');
        assert.equal(file.name, 'clip.wav');
        assert.equal(file.type, 'audio/wav');
        assert.deepEqual(Buffer.from(await file.arrayBuffer()),wav);
      }
      assert.equal(trace.length, 1);
      assert.equal(u.hash, '');
      if (!row.code) {
        lost = true;
        throw new Error('Lost response');
      }
      return new Response(Buffer.from(row.raw,'base64'), {status:row.code, headers:{
        'content-type':'application/json', 'x-should-retry':'true', ...row.headers}});
    }});
  const fetch = client.fetchWithTimeout;
  for (row of cases) {
    const body = structuredClone(row.request);
    trace.length = 0;
    lost = false;
    let outcome;
    try {
      if (row.route !== 'speech') body.file = await toFile(wav,'clip.wav',{type:'audio/wav'});
      const obj = await calls[row.route](client,body,{signal:new AbortController().signal});
      const value = row.route === 'speech' ?
        {digest:createHash('sha256').update(obj.audio).digest('hex'),usage:obj.usage} : obj;
      assert.deepEqual(value,row.expected);
      outcome = 'accepted';
    } catch (e) {
      if (e.status) outcome = String(e.status);
      else if (e instanceof OpenAI.APIConnectionError) outcome = 'lost';
      else if (e instanceof TypeError) outcome = trace.length ? 'reject' : 'blocked';
      else throw e;
    }
    assert.equal(lost, !row.code);
    delete body.file;
    assert.deepEqual(body,row.request);
    assert.equal(client.maxRetries, 2);
    assert.equal(client.fetchWithTimeout, fetch);
    rows[mode+'/'+row.name] = {trace:trace.slice(), outcome};
  }
}
console.log(JSON.stringify({version,node:rows}));
