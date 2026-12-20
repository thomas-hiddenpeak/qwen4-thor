import { readFileSync } from 'node:fs';
import { indexBatchResults } from '../../../tools/serve_responses/batch_results.mjs';

async function* pieces(data) {
  for (let i = 0; i < data.length; i += 71) yield data.subarray(i, i + 71);
}

const observations = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  const input = Buffer.from(row.input_bytes,'base64');
  const files = row.files.map(entry => ({ ...entry, chunks:Buffer.from(entry.chunks,'base64') }));
  observations[name] = [];
  for (const feed of [bytes => bytes, pieces]) {
    try {
      const refs = await indexBatchResults(row.batch, {
        batchId:row.batch_id, request:row.request, inputSha256:row.input_sha256, inputBytes:feed(input),
        files:files.map(entry => ({ ...entry, chunks:feed(entry.chunks) })),
      });
      observations[name].push(refs);
    } catch (error) {
      if (!(error instanceof TypeError)) throw error;
      observations[name].push(null);
    }
  }
}
console.log(JSON.stringify(observations));
