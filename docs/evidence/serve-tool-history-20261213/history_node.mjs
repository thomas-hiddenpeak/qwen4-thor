import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [sdk, compiled] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(sdk, 'index.mjs')));
const {historyPage} = await import(pathToFileURL(resolve(compiled)));
const rows = JSON.parse(readFileSync(0, 'utf8'));
let original = 0, cursor = 0;
for (const row of rows) {
  for (const split of [false, true]) {
    const wires = split ? row.split : [row.wire];
    const query = {...row.query, ...(split ? {limit: 2} : {})};
    let requests = 0;
    const client = new OpenAI({apiKey: 'offline', baseURL: 'https://fixture.invalid/v1', maxRetries: 0,
      fetch: async (url, init) => {
        const target = new URL(url);
        assert.equal(init.method, 'GET');
        assert.equal(target.pathname, row.path);
        assert.equal(requests < wires.length, true);
        const expected = new URLSearchParams(query);
        if (requests) expected.set('after', JSON.parse(wires[requests - 1]).last_id);
        assert.deepEqual(Object.fromEntries(target.searchParams), Object.fromEntries(expected));
        return new Response(wires[requests++], {headers: {'Content-Type': 'application/json'}});
      }});
    const api = row.conversation ? client.conversations.items : client.responses.inputItems;
    let page = await api.list(row.id, query);
    for (let i = 0; i < wires.length; i++) {
      if (i) page = await page.getNextPage();
      const source = JSON.parse(wires[i]);
      assert.deepEqual(page.data, source.data);
      assert.equal(page.has_more, source.has_more);
      assert.equal(page.hasNextPage(), source.has_more);
      const typed = historyPage(page);
      for (let j = 0; j < page.data.length; j++) {
        const raw = source.data[j];
        let expected = null;
        if (['custom_tool_call','function_call'].includes(raw.type)) expected = raw.async;
        if (raw.type === 'tool_search_output') expected = raw.tools.flatMap(t => t.type === 'namespace'
          ? t.tools.map(c => [c.defer_loading, c.async, c.allowed_callers, c.type === 'function' ? c.output_schema : undefined]) : []);
        if (raw.caller?.type === 'program' && raw.type.endsWith('_output')) expected = raw.caller.caller_id;
        assert.deepEqual(typed[j], expected);
      }
    }
    assert.equal(requests, wires.length);
    if (split) cursor += requests;
    else original += requests;
  }
}
console.log(JSON.stringify({original, cursor}));
