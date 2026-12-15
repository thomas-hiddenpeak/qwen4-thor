import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const pkg = process.argv[2];
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const records = JSON.parse(readFileSync(0, 'utf8'));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
async function readError(operation, kind, expectedStatus) {
  try {
    await operation();
  } catch (error) {
    assert.ok(error instanceof kind);
    assert.equal(error.status, expectedStatus);
    return {status: error.status, exception: error.constructor.name,
            code: error.code, param: error.param, type: error.type};
  }
  throw new Error('Expected the original HTTP error');
}

const roles = {};
for (const [role, row] of Object.entries(records)) {
  const owner = new OpenAI({apiKey: 'owner', baseURL: row.url});
  const foreign = new OpenAI({apiKey: 'foreign', baseURL: row.url});
  const foreign_type = await readError(() => owner.responses.create(row.body.foreign_type), OpenAI.BadRequestError, 400);
  const audio_only = await readError(() => owner.responses.create(row.body.audio_only), OpenAI.BadRequestError, 400);
  const response = await owner.responses.retrieve(row.id);
  assert.equal(response.status, 'completed');
  const stored = {id: response.id, colors: JSON.parse(response.output_text), input_tokens: response.usage.input_tokens};
  const denied = await readError(() => foreign.responses.retrieve(row.id), OpenAI.NotFoundError, 404);
  roles[role] = {node: {foreign_type, audio_only, stored, foreign: denied}};
}
process.stdout.write(JSON.stringify({version, roles}));
