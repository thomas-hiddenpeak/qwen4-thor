import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const reader = await import(pathToFileURL(process.argv[2]));
const result = {};
for (const [key, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const read = row.stream ? reader.parseSseWire : reader.parseJsonWire;
  try {
    const item = read(Buffer.from(row.wire)).result;
    result[key] = [item.finish_reason, item.usage];
  } catch (exc) {
    if (!(exc instanceof reader.ProtocolError)) throw exc;
    result[key] = 'rejected';
  }
}
console.log(JSON.stringify(result));
