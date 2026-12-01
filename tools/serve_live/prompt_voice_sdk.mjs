// One LiveWS session against the private native TLS ingress.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { loadSdk } from '../serve_protocol/sdk.mjs';

let configuration = '';
for await (const chunk of process.stdin) {
  configuration += chunk;
  assert.ok(Buffer.byteLength(configuration) <= 65536);
}
const args = JSON.parse(configuration);
const url = new URL(args.base_url);
assert.ok(url.protocol === 'https:' && url.hostname === '127.0.0.1' &&
  url.pathname === '/v1' && !url.username && !url.password && !url.search && !url.hash);
assert.equal(args.version, '7.47.0');
const { OpenAI, version } = loadSdk(args.sdk_directory, args.version);
const { LiveWS } = await import(pathToFileURL(path.join(args.sdk_directory, 'resources/live/ws.mjs')));
const pcm = fs.readFileSync(args.clip);
assert.ok(pcm.length > 0 && pcm.length <= (1 << 20) && pcm.length % 2 === 0);
assert.equal(createHash('sha256').update(pcm).digest('hex'), args.clip_sha256);
const live = new LiveWS(new OpenAI({ baseURL: args.base_url, apiKey: args.api_key, maxRetries: 0 }), {
  ca: fs.readFileSync(args.ca), maxPayload: 4 << 20, perMessageDeflate: false,
  followRedirects: false, handshakeTimeout: 10000, reconnect: null,
});
const events = [];
let connections = 0, received = 0, sentAudio = false, closing = false;
try {
  const closeCode = await new Promise((resolve, reject) => {
    live.on('error', error => reject(new Error(error.error?.error?.code || error.message)));
    live.socket.on('open', () => {
      if (++connections !== 1) return reject(new Error('unexpected Live reconnect'));
      live.send({ type: 'session.start', session: args.session });
    });
    live.on('event', event => {
      try {
        received += Buffer.byteLength(JSON.stringify(event));
        assert.ok(received <= (4 << 20) && events.length < 2048 && event.type !== 'error');
        events.push(event);
        if (event.type === 'session.started' && !sentAudio) {
          sentAudio = true;
          for (const data of [pcm, Buffer.alloc(48000)]) {
            for (let i = 0; i < data.length; i += 24000) {
              live.send({ type: 'session.input_audio.append',
                audio: data.subarray(i, i + 24000).toString('base64') });
            }
          }
        }
        if (event.type === 'session.output_transcript.delta' && !closing) {
          closing = true;
          live.send({ type: 'session.close' });
        }
      } catch (error) { reject(error); }
    });
    live.on('close', (code, reason, unsent) => {
      if (!closing || code !== 1000 || unsent.length) {
        reject(new Error('unexpected Live close ' + code));
      } else resolve(code);
    });
  });
  process.stdout.write(JSON.stringify({ version, events, close_code: closeCode }) + '\n');
} finally {
  if (live.socket.readyState !== 3) live.socket.terminate();
}
