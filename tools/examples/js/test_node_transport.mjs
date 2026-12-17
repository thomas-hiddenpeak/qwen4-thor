// File/configuration checks only; no HTTP listener or connection.
import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { after, test } from 'node:test';
import { rootCertificates } from 'node:tls';
import { fileURLToPath } from 'node:url';
import { completeBodyLength, nodeFetch, readCa } from './node_transport.mjs';

const suppliedDir = process.env.Q4T_CLIENT_TEST_DIR;
const parent = suppliedDir ?? fileURLToPath(new URL('../../../build/', import.meta.url));
if (suppliedDir === undefined) mkdirSync(parent, { recursive: true });
const directory = mkdtempSync(join(parent, 'node-ca-'));
if (suppliedDir === undefined) after(() => rmSync(directory, { recursive: true, force: true }));
const pem = process.env.Q4T_CLIENT_TEST_CA === undefined
  ? Buffer.from(rootCertificates[0], 'ascii') : readFileSync(process.env.Q4T_CLIENT_TEST_CA);
function file(name, value) {
  const path = join(directory, name); writeFileSync(path, value); return path;
}

test('page framing counts bytes and leaves compressed length to the transport', () => {
  for (const [length, encoding, transfer, expected] of [
    ['0003', null, null, true], ['4', null, null, false], ['2', null, null, false],
    ['2', 'identity, identity', null, false], ['23', 'gzip', null, true], ['0', 'gzip', null, false],
    ['4', '', null, false], ['4', 'identity,', null, false],
    ['3', null, 'chunked', false], [null, null, 'Chunked', true],
    ['9'.repeat(5000), null, null, false], ['3, 3', null, null, false],
  ]) {
    const headers = new Headers();
    if (length !== null) headers.set('content-length', length);
    if (encoding !== null) headers.set('content-encoding', encoding);
    if (transfer !== null) headers.set('transfer-encoding', transfer);
    for (const fields of [headers, Object.fromEntries(headers)])
      assert.equal(completeBodyLength(fields, Buffer.byteLength('文')), expected);
  }
});

test('explicit CA is read once and transport retains the validated snapshot', () => {
  const path = file('valid.pem', pem);
  assert.equal(readCa(path), pem.toString('ascii'));
  const fetch = nodeFetch('https://q4t.internal.test/v1', { caFile: path, connectHost: '127.0.0.1' });
  writeFileSync(path, 'changed after construction');
  assert.equal(typeof fetch, 'function');
  assert.throws(() => readCa(path), /PEM/);
});

test('CA reader rejects high-bit aliases, links, empty and oversized input', () => {
  const high = Buffer.from(pem); high[0] |= 128;
  for (const [name, bytes] of [['high.pem', high], ['empty.pem', Buffer.alloc(0)],
    ['large.pem', Buffer.alloc(65537)], ['extra.pem', Buffer.concat([pem, Buffer.from('extra')])]])
    assert.throws(() => readCa(file(name, bytes)));
  const original = file('original.pem', pem), link = join(directory, 'link.pem');
  symlinkSync(original, link); assert.throws(() => readCa(link));
});

test('transport rejects foreign origins, credentials and invalid request shapes before IO', async () => {
  const fetch = nodeFetch('https://q4t.internal.test/v1', { connectHost: '127.0.0.1' });
  for (const url of ['https://elsewhere.test/v1/models', 'http://q4t.internal.test/v1/models',
    'https://secret@q4t.internal.test/v1/models']) await assert.rejects(fetch(url));
  for (const init of [{ method: 'PUT' }, { method: 'POST', body: {} },
    { method: 'POST', body: Buffer.alloc(16 * 1024 * 1024 + 1) }])
    await assert.rejects(fetch('https://q4t.internal.test/v1/models', init));
});
