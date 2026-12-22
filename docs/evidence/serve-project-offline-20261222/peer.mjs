/** Explicitly trap every transport attempt, including polling by ID. */
import { readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const moduleAt = file => import(pathToFileURL(resolve(file)));
const { ResponsesReleaseLookup, ReleaseLookupError } =
  await moduleAt('tools/examples/js/response_project_receipt.mjs');
const { default: OpenAI } = await moduleAt(join(process.argv[2], 'index.mjs'));
const { version } = JSON.parse(readFileSync(join(process.argv[2], 'package.json')));
const { directory, settings, wrong, omit } = JSON.parse(readFileSync(0, 'utf8'));
const sent = [];
const api = new OpenAI({
  apiKey: wrong ? 'other' : 'sample-credential',
  baseURL: 'https://q4t.invalid/v1',
  fetch: async (_, init) => {
    sent.push(init.method);
    throw new Error('offline transport');
  },
});
const app = new ResponsesReleaseLookup(directory, api, settings);
let result;
try {
  result = (await app.resume(omit ? {} : { capabilities: null })).publication_revision;
} catch (error) {
  if (sent.length) result = 'attempt';
  else if (error instanceof ReleaseLookupError) result = error.code;
  else throw error;
}
console.log(JSON.stringify({ version, sent, result }));
