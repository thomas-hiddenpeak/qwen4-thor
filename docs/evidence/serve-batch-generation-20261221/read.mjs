import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { indexBatchResults, readBatchGeneration } from '../../../tools/serve_responses/batch_results.mjs';
const rows = JSON.parse(readFileSync(0, 'utf8'));
const results = {};
for (const [name, item] of Object.entries(rows)) {
  const inputBytes = Buffer.from(item.input_bytes, 'base64');
  const files = item.files.map(v => ({...v, chunks:Buffer.from(v.chunks, 'base64')}));
  const byId = new Map(files.map(v => [v.file.id, v.chunks]));
  const refs = await indexBatchResults(item.batch, {batchId:item.batch_id, request:item.request,
    inputSha256:item.input_sha256, inputBytes, files, bindInputs:true});
  results[name] = refs.map(ref => {
    const inputLine = inputBytes.subarray(ref.input_offset, ref.input_offset + ref.input_bytes);
    const resultLine = byId.get(ref.file_id).subarray(ref.offset, ref.offset + ref.bytes);
    let value;
    try {
      value = readBatchGeneration(ref, {inputLine, resultLine});
    } catch (e) {
      if (ref.status_code === 200) {
        assert.equal(e.constructor.name, 'ResponseStreamProtocolError');
        assert.match(e.message, /Invalid (program|reasoning) snapshot/);
      } else {
        assert.equal(e.message, 'Batch results: expected a bound HTTP 200 generation');
      }
      return ref.status_code === 200 ? 'blocked' : 'error';
    }
    if (name === 'original') {
      const part = value.output.at(-1).content[0];
      assert(part.type === 'output_text' && JSON.parse(part.text).declared === 219);
      assert.equal(Object.keys(JSON.parse(part.text)).length, 1);
    }
    return ref.endpoint === '/v1/responses'
      ? [value.status, value.output.map(v => v.type)] : value.finish_reason;
  });
}
process.stdout.write(JSON.stringify(results));
