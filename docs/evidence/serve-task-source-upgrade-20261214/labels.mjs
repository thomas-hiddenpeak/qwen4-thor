import { readFileSync } from 'node:fs';
import { parseJsonWire, parseSseWire } from '../../../tools/examples/js/chat_client.mjs';

const rows = process.argv.slice(2).map(file => {
  const raw = readFileSync(file);
  const result = (raw.toString('utf8', 0, 5) === 'data:' ? parseSseWire : parseJsonWire)(raw).result;
  return [result.id, Object.hasOwn(result, 'metadata'), result.metadata ?? null,
    result.choices?.length ?? 1];
});
process.stdout.write(JSON.stringify(rows));
