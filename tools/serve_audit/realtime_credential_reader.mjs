// The response is delivered to the in-memory consumer; only the parent writes public evidence.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {createInterface} from 'node:readline';
import {pathToFileURL} from 'node:url';

async function main() {
  const root = resolve(process.argv[2]);
  const {name, version} = JSON.parse(readFileSync(resolve(root, 'package.json')));
  const {default: OpenAI} = await import(pathToFileURL(resolve(root, 'index.mjs')));
  const lines = createInterface({input:process.stdin, crlfDelay:Infinity})[Symbol.asyncIterator]();
  const cfg = JSON.parse((await lines.next()).value);
  const base = new URL(cfg.base);
  assert.deepEqual([name, version, base.protocol, base.hostname, base.pathname,
                    base.username, base.password, base.search, base.hash],
                   ['openai', cfg.version, 'https:', '127.0.0.1', '/v1', '', '', '', '']);
  let wire;
  async function observe(input, init) {
    const request = new Request(input,init);
    const url = new URL(request.url);
    if (url.href === 'data:,' && request.method === 'GET') return fetch(request);
    assert.equal(url.origin,base.origin);
    assert.ok(!wire && request.headers.get('authorization') === 'Bearer '+cfg.key);
    const body = await request.clone().json();
    const response = await fetch(request);
    const raw = Buffer.from(await response.clone().arrayBuffer());
    assert.ok(raw.length <= 262144);
    wire = {method:request.method,path:url.pathname,query:url.search.slice(1),body,
      beta:request.headers.get('openai-beta'),sdk_language:request.headers.get('x-stainless-lang'),
      sdk_version:request.headers.get('x-stainless-package-version'),status:response.status,
      trace:response.headers.get('x-request-id'),cache:response.headers.get('cache-control'),
      mime:response.headers.get('content-type').split(';')[0],reply:JSON.parse(raw),
      wire_sha256:createHash('sha256').update(raw).digest('hex')};
    return response;
  }
  const client = new OpenAI({apiKey:cfg.key,baseURL:base.href,fetch:observe,maxRetries:0,timeout:25000});
  const emit = value => process.stdout.write(JSON.stringify(value)+'\n');
  emit({version});
  const available = {standard:client.realtime.clientSecrets,legacy:client.beta.realtime.sessions,
    transcription:client.beta.realtime.transcriptionSessions,translation:client.realtime.translations?.clientSecrets};
  for await (const line of lines) {
    const {kind,params} = JSON.parse(line);
    assert.ok(Object.hasOwn(available,kind));
    const since = Math.floor(Date.now()/1000);
    wire = undefined;
    const target = available[kind];
    const parsed = target ? await target.create(params) :
      await client.post('/realtime/translations/client_secrets',{body:params});
    assert.ok(wire);
    emit({wire,parsed,accessor:target ? 'resource' : 'generic',since,until:Math.floor(Date.now()/1000)});
  }
}
main().catch(error => {
  process.stderr.write('Credential reader failed ('+error.name+')\n');
  process.exitCode=1;
});
