/** Resolve actual exports against this checkout, with each recorded SDK. */
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const sdk = process.argv[2];
const {version} = JSON.parse(readFileSync(resolve(sdk, 'package.json')));
const {default:OpenAI} = await import(pathToFileURL(resolve(sdk, 'index.mjs')));
assert.equal(typeof OpenAI, 'function');
const rows = JSON.parse(readFileSync(0,'utf8'));
const readers = {};
for (const row of rows) {
  if (row.sdk !== 'node-'+version || !row.direct_first_send) continue;
  const values = row.direct_first_send.split(' ');
  for (const pair of values) {
    const [file,name] = pair.split(':');
    assert.equal(typeof (await import(pathToFileURL(resolve(file))))[name], 'function');
  }
  readers[row.target] = values;
}
assert.equal(Object.keys(readers).length, 20);
console.log(JSON.stringify({['node-'+version]: readers}));
