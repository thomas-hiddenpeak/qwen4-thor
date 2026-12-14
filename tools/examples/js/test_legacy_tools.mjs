import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { ExactJsonNumber, ProtocolError } from './chat_client.mjs';
import { migrateLegacyFunctions as migrate } from './legacy_tools.mjs';

const fixture = new URL('../../../tests/fixtures/legacy_functions.json', import.meta.url);
const {invalid, named} = JSON.parse(readFileSync(fixture));

test('named strict declaration and historical text are independent', () => {
  const source = structuredClone(named);
  const result = migrate(source);
  assert.deepEqual(source, named);
  for (const key of ['model', 'messages', 'metadata', 'stream', 'stream_options']) {
    assert.deepEqual(result[key], source[key]);
  }
  assert.ok(!Object.hasOwn(result, 'functions') && !Object.hasOwn(result, 'function_call'));
  assert.equal(result.parallel_tool_calls, false);
  assert.deepEqual(result.tool_choice, {type:'function', function:{name:'c'}});
  assert.deepEqual(result.tools, source.functions.map(fn => ({type:'function', function:fn})));
  result.tool_choice.function.name = 'b';
  result.tools[2].function.parameters.required.length = 0;
  result.messages[1].function_call.arguments = '{}';
  assert.deepEqual(source, named);
});

test('only an explicit true enables parallel calls, selection never expands', () => {
  for (const parallel of [false, true]) {
    for (const choice of [null, 'none', 'auto']) {
      const result = migrate({...named, parallel_tool_calls:parallel, function_call:choice});
      assert.equal(result.parallel_tool_calls, parallel);
      assert.equal(Object.hasOwn(result, 'tool_choice'), choice !== null);
      assert.equal(result.tool_choice ?? null, choice);
    }
  }
  const bare = migrate({messages:named.messages, function_call:'none'});
  assert.ok(!Object.hasOwn(bare, 'tools'));
  assert.equal(bare.tool_choice, 'none');
});

test('exact numbers in nested schemas and the definition count limit', () => {
  const values = [2n**63n + 1n, new ExactJsonNumber('0.10000000000000000001')];
  const functions = Array.from({length:128}, (_,i) => ({name:'f_'+i}));
  functions.at(-1).parameters = {enum:values};
  const request = {messages:named.messages, functions};
  const actual = migrate(request).tools.at(-1).function.parameters.enum;
  assert.deepEqual(actual.map(String), values.map(String));
  functions.push({name:'excess'});
  assert.throws(() => migrate(request), {message:'functions'});
});

test('ambiguous or invalid controls fail without mutating the request', () => {
  for (const [path, fields] of invalid) {
    const input = {messages:[{role:'user', content:'q'}], ...fields};
    const original = structuredClone(input);
    assert.throws(() => migrate(input), error => error instanceof ProtocolError && error.message === path);
    assert.deepEqual(input, original);
  }
});
