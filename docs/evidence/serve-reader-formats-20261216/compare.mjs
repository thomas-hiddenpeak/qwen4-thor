import { createInterface } from 'node:readline';
import { pathToFileURL } from 'node:url';

const chat = await import(pathToFileURL(process.argv[2] + '/tools/examples/js/chat_client.mjs'));
const stream = await import(pathToFileURL(process.argv[2] + '/tools/serve_responses/stream_client.mjs'));
function accepts(fn, ErrorType) {
  try { fn(); return true; }
  catch (e) { if (e instanceof ErrorType) return false; throw e; }
}
for await (const line of createInterface({ input: process.stdin })) {
  const { request, result, body, resource } = JSON.parse(line);
  console.log(JSON.stringify([
    accepts(() => chat.validateToolSelection(request, result), chat.ProtocolError),
    accepts(() => stream.readResponseResource(resource, { request: body }), stream.ResponseStreamProtocolError)
  ]));
}
