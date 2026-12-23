// SDK business witness for a deployment-owned MediaWiki Action API.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {loadSdk} from '../serve_protocol/sdk.mjs';

const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const plan = JSON.parse(Buffer.concat(chunks).toString());
const {OpenAI, version} = loadSdk(plan.sdk);
const provider = plan.provider ?? 'mediawiki_opensearch';
assert.ok(['mediawiki_opensearch', 'mediawiki_search'].includes(provider));
const fullText = provider === 'mediawiki_search';
const requests = [];
async function capture(input, init) {
  assert.ok(requests.length < 10, 'full-text business request budget exceeded');
  const url = new URL(input instanceof Request ? input.url : input);
  const row = {method: init?.method ?? 'GET', path: url.pathname};
  requests.push(row);
  const result = await fetch(input, init);
  row.status = result.status;
  return result;
}
const client = key => new OpenAI({
  baseURL: plan.base, apiKey: key, maxRetries: 0, timeout: 90_000,
  ...(fullText && {fetch: capture})
});
const owner = client(plan.key);
const peer = client(plan.other);
const save = (name, value) => writeFileSync(resolve(plan.output, name + '.json'),
  JSON.stringify(value) + '\n', {flag: 'wx', mode: 0o600});
const task = fullText ?
  'In the retrieved release notes, what word names the capability that list=prefixsearch now supports? ' +
  'Reply with just that word followed by the exact citation_marker from the retrieved page.' :
  'Which parameter contains the required search string for MediaWiki action=opensearch? ' +
  'Reply with only the parameter name followed by the exact citation_marker from the retrieved page.';
const query = fullText ? 'prefixsearch opensearch' : 'API:Opensearch';
const marker = '[source](<' + plan.source + '>)';

function verifyAnswer(text, annotations, nested) {
  assert.ok(annotations.length > 0, 'answer lacks a source citation');
  for (const item of annotations) {
    assert.equal(item.type, 'url_citation');
    const citation = nested ? item.url_citation : item;
    assert.equal(citation.url, plan.source);
    assert.match(citation.title, fullText ? /Release notes\/1\.25/i : /opensearch/i);
    assert.equal(Array.from(text).slice(citation.start_index, citation.end_index).join(''), marker);
  }
  const answer = text.replaceAll(marker, '').trim();
  assert.match(answer, fullText ? /^[`*]*continuation[`*]*[.!]?$/i : /^[`*]*search[`*]*[.!]?$/i,
    'answer did not match the documented fact');
}

const options = {model: plan.model, temperature: 0};
const chat = {...options, enable_thinking: false, max_completion_tokens: 192,
  messages: [{role: 'system', content: task}, {role: 'user', content: query}],
  web_search_options: {search_context_size: 'low'}};
const outcome = {sdk: version, source: plan.source, query, responses: []};
try {
  const pre = await owner.post('/chat/preflight', {body: {request: chat, include_prompt: true}});
  assert.ok(pre.prompt.includes(plan.source) && pre.prompt.includes(plan.digest),
    'independently acquired page digest missing from actual Chat prompt');
  if (fullText) assert.ok(pre.prompt.includes('list=prefixsearch now supports continuation'));
  outcome.prompt_sha256 = createHash('sha256').update(pre.prompt).digest('hex');
  const completion = await owner.chat.completions.create(chat);
  save('sdk-chat', completion);
  const choice = completion.choices[0];
  assert.equal(choice.finish_reason, 'stop');
  verifyAnswer(choice.message.content, choice.message.annotations, true);
  outcome.chat = choice.message.content;
  for (const offline of [false, true]) {
    const request = {...options, input: task, max_output_tokens: 512, max_tool_calls: 1,
      instructions: (fullText ? 'Search once using exactly this query: ' : 'Search once using exactly this title: ') + query +
        '. Answer from the returned page. Copy its citation_marker exactly, including angle brackets.',
      reasoning: {effort: 'none'}, parallel_tool_calls: false, store: true,
      tools: [{type: 'web_search', search_context_size: 'low', external_web_access: !offline}],
      tool_choice: {type: 'web_search'}, include: ['web_search_call.action.sources']};
    let response, events;
    if (offline) {
      events = [];
      const stream = await owner.responses.create({...request, stream: true});
      for await (const event of stream) events.push(event);
      save('sdk-offline-events', events);
      assert.equal(events.at(-1)?.type, 'response.completed');
      assert.deepEqual(events.map(event => event.sequence_number), events.map((_, i) => i));
      response = events.at(-1).response;
    } else {
      response = await owner.responses.create(request);
    }
    save(offline ? 'sdk-offline' : 'sdk-live', response);
    assert.equal(response.status, 'completed');
    const calls = response.output.filter(item => item.type === 'web_search_call');
    assert.equal(calls.length, 1);
    assert.equal(calls[0].status, 'completed');
    assert.equal(calls[0].action.type, 'search');
    if (fullText) assert.deepEqual(calls[0].action.queries ?? [calls[0].action.query], [query]);
    assert.deepEqual(calls[0].action.sources.map(item => item.url), [plan.source]);
    const parts = response.output.filter(item => item.type === 'message')
      .flatMap(item => item.content).filter(part => part.type === 'output_text');
    assert.equal(parts.length, 1);
    verifyAnswer(parts[0].text, parts[0].annotations, false);
    const stored = await owner.responses.retrieve(response.id, {include: ['web_search_call.action.sources']});
    assert.deepEqual(stored.output, response.output);
    await assert.rejects(peer.responses.retrieve(response.id), error => error.status === 404);
    outcome.responses.push({id: response.id, offline, answer: parts[0].text, events: events?.length || 0,
      stored: true, peer: 404, source: calls[0].action.sources[0].url});
  }
  await assert.rejects(peer.chat.completions.create(chat), error =>
    error.status === 403 && error.error?.code === 'web_search_not_configured');
  outcome.foreign_search = 403;
} finally {
  const result = await owner.chat.completions.create({...options, max_tokens: 32,
    chat_template_kwargs: {enable_thinking: false},
    messages: [{role: 'user', content: 'Compute 17 + 25. Reply only with the integer.'}]});
  save('sdk-independent', result);
  outcome.independent = result.choices[0].message.content.trim();
  assert.equal(outcome.independent, '42');
  if (fullText) outcome.requests = requests;
  save('sdk-business', outcome);
}
process.stdout.write(JSON.stringify(outcome));
