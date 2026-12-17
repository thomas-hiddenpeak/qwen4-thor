/** Use one generated SDK write with retries and redirect following disabled.
 * Keep the original client for reads. If the reply is lost, reconcile before
 * submitting another write. Only the disposable view is consumed.
 */
export function singleWriteClient(client) {
  const scoped = client.withOptions({maxRetries: 0});
  if (scoped === client || typeof scoped.request !== 'function' ||
      typeof scoped.buildURL !== 'function') {
    throw new TypeError('Expected a private SDK request client');
  }
  if (/[?#]/.test(scoped.baseURL) || /[?#]/.test(scoped.buildURL('/', {}))) {
    throw new TypeError('Unexpected SDK query on write');
  }
  checkFetchOptions(scoped.fetchOptions);
  const request = scoped.request.bind(scoped);
  // A fresh SDK copy would discard the request guard.
  scoped.withOptions = () => {
    throw new TypeError('Configure options before creating a single-write client');
  };
  let used = false;
  scoped.request = options => {
    const reused = used;
    used = true;
    // SDK options may be a promise (including multipart preparation). Return
    // the original APIPromise so callers retain asResponse() and withResponse().
    const guarded = Promise.resolve(options).then(opts => {
      if (reused) throw new TypeError('Single-write client already used');
      if (!['POST', 'PUT', 'PATCH', 'DELETE'].includes(String(opts.method).toUpperCase())) {
        throw new TypeError('Expected an SDK write');
      }
      if (typeof opts.path !== 'string' || !opts.path.startsWith('/') ||
          opts.path.startsWith('//') || /[?#\\]/.test(opts.path)) {
        throw new TypeError('Expected a relative SDK resource path');
      }
      checkFetchOptions(opts.fetchOptions);
      return {...opts, maxRetries: 0, fetchOptions: {...opts.fetchOptions, redirect: 'error'}};
    });
    return request(guarded, 0);
  };
  return scoped;
}

// These Fetch options would overwrite the SDK serialization or caller abort.
function checkFetchOptions(options = {}) {
  if (['method', 'headers', 'body', 'signal'].some(k => Object.hasOwn(options, k))) {
    throw new TypeError('Unexpected SDK fetch override');
  }
}
