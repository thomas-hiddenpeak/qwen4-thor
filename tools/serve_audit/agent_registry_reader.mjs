// Run the Agent resource calls with the Node package selected by the matrix.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {createInterface} from 'node:readline';
import {pathToFileURL} from 'node:url';

const root = resolve(process.argv[2]);
const {name, version} = JSON.parse(readFileSync(resolve(root, 'package.json')));
assert.equal(name, 'openai');
const {default: OpenAI} = await import(pathToFileURL(resolve(root, 'index.mjs')));
const lines = createInterface({input: process.stdin, crlfDelay: Infinity})[Symbol.asyncIterator]();
const cfg = JSON.parse((await lines.next()).value);
const base = new URL(cfg.base);
assert.deepEqual([base.protocol, base.hostname, base.pathname], ['https:', '127.0.0.1', '/v1']);
assert.equal(version, cfg.version);
assert.notEqual(cfg.owner, cfg.peer);
const roles = new Map(['owner', 'peer'].map(role => ['Bearer ' + cfg[role], role]));
let wire;
async function capture(input, init) {
  const req = new Request(input, init);
  const url = new URL(req.url);
  if (url.href === 'data:,' && req.method === 'GET') return fetch(req);
  assert.equal(url.origin, base.origin);
  assert.equal(wire, undefined);
  const role = roles.get(req.headers.get('authorization'));
  assert.ok(role);
  const body = await req.clone().text();
  const res = await fetch(req, {redirect: 'error'});
  const payload = Buffer.from(await res.clone().arrayBuffer());
  wire = {method: req.method, path: url.pathname, query: url.search.slice(1), role,
          beta: req.headers.get('openai-beta'), body: body ? JSON.parse(body) : null,
          status: res.status, trace: res.headers.get('x-request-id'),
          mime: res.headers.get('content-type').split(';')[0], reply: payload.length ? JSON.parse(payload.toString()) : null};
  if (cfg.capture_sdk_headers) {
    wire.lang = req.headers.get('x-stainless-lang');
    wire.version = req.headers.get('x-stainless-package-version');
  }
  if (cfg.capture_request_size) wire.request_body_bytes = Buffer.byteLength(body);
  if (res.status === 202) wire.body_bytes = payload.length;
  return res;
}
const clients = Object.fromEntries(['owner', 'peer'].map(role => [role, new OpenAI({
  apiKey: cfg[role], baseURL: cfg.base, fetch: capture, timeout: (cfg.timeout_seconds ?? 20) * 1000, maxRetries: 0,
})]));
const assistants = cfg.family === 'assistants';
const perMethod = ['project-review', 'public-method'].includes(cfg.family);
const native = assistants || typeof clients.owner.beta?.agents?.create === 'function';
const send = value => process.stdout.write(JSON.stringify(value) + '\n');
send({version, mode: perMethod ? 'per-method' : (native ? 'resource' : 'generic')});
let previous;
for await (const line of lines) {
  const c = JSON.parse(line);
  const api = clients[c.role];
  wire = undefined;
  let parsed;
  let accessor;
  try {
    if (perMethod) {
      const resource = c.resource_path.reduce((parent, name) => parent?.[name], api);
      accessor = typeof resource?.[c.op] === 'function' ? 'resource' : 'generic';
      if (accessor === 'resource') {
        const args = c.ident ? [c.ident] : [];
        if (!c.ident || Object.keys(c.fields).length) args.push(c.fields);
        parsed = await resource[c.op](...args);
      } else {
        const options = c.verb === 'POST' && !c.bodyless ? {body: c.fields} : {};
        parsed = await api[c.verb.toLowerCase()](c.path, options);
      }
    } else if (native) {
      let result;
      if (assistants) {
        const threads = api.beta.threads;
        const targets = {assistants: api.beta.assistants, threads, runs: threads.runs,
                         steps: threads.runs.steps, messages: threads.messages};
        const op = {create_and_run: 'createAndRun', submit_tool_outputs: 'submitToolOutputs'}[c.op] ?? c.op;
        const args = c.ident ? [c.ident] : [];
        result = await targets[c.resource][op](...args, {...c.parents, ...c.fields});
      } else if (cfg.family === 'session-history') {
        const resource = c.resource_path.reduce((parent, name) => parent[name], api.beta.agents.sessions);
        result = await resource[c.op](c.ident, {...c.parents, ...c.fields});
      } else if (c.op === 'next_page') {
        assert.equal(previous.hasNextPage(), true);
        result = await previous.getNextPage();
      } else {
        const agents = api.beta.agents;
        const targets = {agents, sessions: agents.sessions, vaults: agents.vaults,
                         credentials: agents.vaults.credentials, automations: agents.automations,
                         invocations: agents.automations.invocations, turns: agents.sessions.turns,
                         turn_items: agents.sessions.turns.items};
        const resource = c.resource ?? 'agents';
        if (['environments', 'templates', 'environment_files', 'events', 'items'].includes(resource)) {
          Object.assign(targets, {environments: agents.environments, templates: agents.environments.templates,
            environment_files: agents.environments.files, events: agents.sessions.events, items: agents.sessions.items});
        }
        const args = c.ident ? [c.ident] : [];
        let fields = c.fields;
        const parent = {credentials: 'vault_id', invocations: 'automation_id', turns: 'session_id'}[resource];
        if (parent) {
          if (['create', 'list'].includes(c.op)) args.push(c[parent]);
          else fields = {...fields, [parent]: c[parent]};
        } else if (['environment_files', 'events', 'items'].includes(resource)) {
          args.push(resource === 'environment_files' ? c.environment_id : c.session_id);
        } else if (resource === 'turn_items') {
          args.push(c.turn_id);
          fields = {...fields, session_id: c.session_id};
        }
        result = await targets[resource][c.op](...args, fields);
      }
      if (c.op === 'list') previous = result;
      parsed = ['list', 'next_page'].includes(c.op) ? {...result.body, data: result.data} : result;
    } else {
      const options = {headers: {'OpenAI-Beta': 'agents=v1'}};
      if (c.verb === 'GET') options.query = c.fields;
      if (c.verb === 'POST' && !c.bodyless) options.body = c.fields;
      parsed = await api[c.verb.toLowerCase()](c.path, options);
    }
  } catch (error) {
    if (!(error instanceof OpenAI.NotFoundError) && !(error instanceof OpenAI.APIError &&
        (error.status === c.expected_error || (perMethod && cfg.capture_http_errors && wire)))) throw error;
    parsed = null;
  }
  if (parsed === undefined && ((c.resource === 'events' && c.op === 'create' && wire?.status === 202) ||
      (perMethod && c.verb === 'DELETE' && wire?.status === 200))) parsed = null;
  assert.ok(wire?.trace);
  send(perMethod ? {wire, parsed, accessor} : {wire, parsed});
}
