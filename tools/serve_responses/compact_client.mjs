import {readCompactWindow} from './stream_client.mjs';
import {singleWriteClient} from './write_client.mjs';

const record = value => value !== null && typeof value === 'object' &&
  [null, Object.prototype].includes(Object.getPrototypeOf(value));

/** Send one compact request and check its raw reply before SDK decoding. */
export async function compactWindow(client, request, options = {}) {
  if (!record(request) || !record(options) ||
      Object.keys(options).some(key => !['beta', 'multiAgent', 'signal'].includes(key))) {
    throw new TypeError('Expected a compact request and selector options');
  }
  const {beta = false, multiAgent = false, signal} = options;
  if (typeof beta !== 'boolean' || typeof multiAgent !== 'boolean') {
    throw new TypeError('Expected boolean beta and multiAgent selectors');
  }
  const path = '/responses/compact' + (beta ? '?beta=true' : '');
  const send = {body:request, signal};
  if (multiAgent) send.headers = {'OpenAI-Beta':'responses_multi_agent=v1'};
  return readCompactWindow(singleWriteClient(client).post(path, send), {multiAgent});
}
