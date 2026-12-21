// Read a named SDK request after it has finished, including when validation fails.
function expect(condition, field) {
  if (!condition) throw new TypeError(`Invalid Evals response field ${field}`);
}

function record(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function checkedError(error, field) {
  expect(error === null || (record(error) && typeof error.code === 'string' &&
    typeof error.message === 'string'), field);
}

const isString = value => typeof value === 'string';
const isCount = value => Number.isSafeInteger(value) && value >= 0;

function fields(value, names, valid, prefix = '') {
  for (const name of names) expect(valid(value[name]), prefix + name);
}

function rows(values, field, check) {
  expect(Array.isArray(values), field);
  for (const [index, value] of values.entries()) {
    const path = field + '[' + index + ']';
    expect(record(value), path);
    check(value, path + '.');
  }
}

const tokenCounts = ['prompt_tokens', 'completion_tokens', 'total_tokens', 'cached_tokens'];

function checkedSample(sample) {
  expect(record(sample), 'sample');
  checkedError(sample.error, 'sample.error');
  fields(sample, ['finish_reason', 'model'], isString, 'sample.');
  fields(sample, ['temperature', 'top_p'], Number.isFinite, 'sample.');
  fields(sample, ['max_completion_tokens', 'seed'], Number.isInteger, 'sample.');
  expect(record(sample.usage), 'sample.usage');
  fields(sample.usage, tokenCounts, Number.isInteger, 'sample.usage.');
  rows(sample.input, 'sample.input', (message, path) => {
    fields(message, ['role', 'content'], isString, path);
  });
  rows(sample.output, 'sample.output', (message, path) => {
    for (const key of ['role', 'content']) {
      if (Object.hasOwn(message, key)) expect(isString(message[key]), path + key);
    }
  });
}

function checkedGrade(grade, path) {
  expect(isString(grade.name), path + 'name');
  expect(Number.isFinite(grade.score), path + 'score');
  expect(typeof grade.passed === 'boolean', path + 'passed');
  if (Object.hasOwn(grade, 'type')) expect(isString(grade.type), path + 'type');
  if (Object.hasOwn(grade, 'sample')) {
    expect(grade.sample === null || record(grade.sample), path + 'sample');
  }
}

function checkedRun(value) {
  fields(value, ['eval_id', 'report_url'], isString);
  expect(['queued', 'in_progress', 'completed', 'failed', 'canceled'].includes(value.status), 'status');
  expect(record(value.data_source), 'data_source');
  expect(record(value.result_counts), 'result_counts');
  const counts = value.result_counts;
  fields(counts, ['total', 'errored', 'failed', 'passed'], isCount, 'result_counts.');
  expect(counts.passed + counts.failed + counts.errored === counts.total, 'result_counts');
  checkedError(value.error, 'error');
  for (const key of ['model', 'name']) {
    expect(value[key] === null || isString(value[key]), key);
  }
  if (value.per_model_usage !== null) {
    // Sampling, graders and embeddings share a per-model aggregate. Calls
    // can be committed before the corresponding result becomes visible.
    const names = new Set();
    rows(value.per_model_usage, 'per_model_usage', (usage, path) => {
      const name = usage.model_name;
      expect(isString(name) && name.length && !names.has(name) &&
        (!Object.hasOwn(usage, 'run_model_name') || usage.run_model_name === name), path + 'model_name');
      names.add(name);
      fields(usage, ['invocation_count', ...tokenCounts], isCount, path);
      expect(usage.invocation_count > 0, path + 'invocation_count');
      expect(usage.total_tokens === usage.prompt_tokens + usage.completion_tokens, path + 'total_tokens');
      expect(usage.cached_tokens <= usage.prompt_tokens, path + 'cached_tokens');
    });
  }
  if (value.per_testing_criteria_results !== null) {
    let failed = 0;
    rows(value.per_testing_criteria_results, 'per_testing_criteria_results', (result, path) => {
      expect(isString(result.testing_criteria), path + 'testing_criteria');
      fields(result, ['passed', 'failed'], isCount, path);
      // An errored row may have finished only a prefix of its graders.
      const graded = result.passed + result.failed;
      expect(result.passed >= counts.passed && graded >= counts.total - counts.errored
             && graded <= counts.total, path + 'passed');
      failed += result.failed;
    });
    expect(failed >= counts.failed, 'per_testing_criteria_results');
  }
}

function checkedResource(kind, value) {
  expect(record(value) && value.object === kind, 'object');
  expect(isString(value.id) && value.id.length > 0, 'id');
  expect(Number.isInteger(value.created_at), 'created_at');
  if (kind === 'eval.run.output_item') {
    fields(value, ['run_id', 'eval_id'], isString);
    expect(['pass', 'fail', 'error'].includes(value.status), 'status');
    expect(Number.isInteger(value.datasource_item_id), 'datasource_item_id');
    expect(record(value.datasource_item), 'datasource_item');
    checkedSample(value.sample);
    rows(value.results, 'results', checkedGrade);
    // Reuse the server's verdicts. The SDK may have rounded a decimal threshold.
    if (value.status === 'pass' || value.status === 'fail') {
      expect((value.status === 'pass') === value.results.every(grade => grade.passed), 'status');
    }
    if (value.status === 'error') expect(value.sample.error !== null, 'sample.error');
    return value;
  }
  expect(kind === 'eval' || kind === 'eval.run', 'object');
  expect(value.metadata === null || (record(value.metadata) &&
    Object.values(value.metadata).every(isString)), 'metadata');
  if (kind === 'eval.run') {
    checkedRun(value);
  } else {
    expect(isString(value.name), 'name');
    expect(record(value.data_source_config), 'data_source_config');
    expect(Array.isArray(value.testing_criteria) && value.testing_criteria.every(record),
           'testing_criteria');
  }
  return value;
}

export async function readEvalResource(kind, request) {
  const response = await request.asResponse();
  // Creation, unlike a GET or a marked lookup, may return 201.
  const opts = (await request.responsePromise)?.options;
  const method = String(opts?.method ?? '').toUpperCase();
  const path = opts?.path?.split('?')[0].replace(/\/+$/, '');
  const create = method === 'POST' && !opts.body?.q4t_replay_only &&
    (kind === 'eval' && path === '/evals' || kind === 'eval.run' && /^\/evals\/[^/]+\/runs$/.test(path));
  const resource = checkedResource(kind, await readEvalJSON(response, false, create));
  if (path && (method === 'GET' || method === 'POST')) {
    // The older SDK omits /cancel. Both routes identify the same run.
    const target = method === 'POST' && kind === 'eval.run' ? path.replace(/\/cancel$/, '') : path;
    if (!create) expect(decodeURIComponent(target.split('/').at(-1)) === resource.id, 'id');
    const parents = requestedParent({pathname:create ? target : target.slice(0, target.lastIndexOf('/'))});
    if (parents) expect(JSON.stringify(parentIds(kind, resource)) === JSON.stringify(parents), 'parent');
  }
  return resource;
}

// A marked lookup always returns 200, including for a creation whose
// original success status was 201. Inspect bytes before duplicate fields
// or rounded counts can disappear in response.json().
async function readEvalJSON(response, page = false, created = false) {
  const h = response.headers, media = h.get('content-type') ?? '';
  const length = h.get('content-length'), transfer = h.get('transfer-encoding');
  const coding = (h.get('content-encoding') ?? 'identity').toLowerCase().split(',').map(x => x.trim());
  if ((response.status !== 200 && !(created && response.status === 201)) ||
      h.has('content-range') || media.includes(',') ||
      media.split(';')[0].trim().toLowerCase() !== 'application/json' ||
      (transfer !== null && (length !== null || transfer.trim().toLowerCase() !== 'chunked')) ||
      coding.some(v => !['gzip','x-gzip','br','deflate','zstd','identity'].includes(v)) ||
      (length !== null && (!/^[0-9]+$/.test(length) || !/[1-9]/.test(length)))) {
    await response.body?.cancel().catch(() => {});
    expect(false, 'headers');
  }
  const bytes = await response.arrayBuffer();
  if (length !== null && coding.every(v => v === 'identity'))
    expect(length.replace(/^0+/, '') === String(bytes.byteLength), 'length');
  const invalid = new WeakMap();
  let fields = 0, quoted = false, text, data;
  try {
    text = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(bytes);
    data = JSON.parse(text, function (key, value, context) {
      if (record(value)) fields += Object.keys(value).length;
      // Match Python's exact integer fields. Do not impose token-counter
      // constraints on arbitrary fields in the dataset or grading criteria.
      if (Number.isSafeInteger(value) && !/^-?[0-9]+$/.test(context?.source ?? '')) {
        if (!invalid.has(this)) invalid.set(this, new Set());
        invalid.get(this).add(key);
      }
      return value;
    });
  } catch {
    throw new TypeError('Invalid Evals response field JSON');
  }
  for (let i = 0; i < text.length; ++i) {
    if (quoted && text[i] === '\\') ++i;
    else if (text[i] === '"') quoted = !quoted;
    else if (!quoted && text[i] === ':') --fields;
  }
  expect(!fields && record(data), 'unique object');
  const exact = (item, keys) => {
    for (const key of keys) expect(!invalid.get(item)?.has(key), key);
  };
  const items = page ? data.data : [data];
  expect(Array.isArray(items), 'data');
  for (const item of items) {
    expect(record(item), 'data');
    exact(item, ['created_at']);
    expect(isCount(item.created_at), 'created_at');
    if (item.object === 'eval.run.output_item') {
      exact(item, ['datasource_item_id']);
      expect(isCount(item.datasource_item_id), 'datasource_item_id');
    }
    if (item.object !== 'eval.run') continue;
    exact(item.result_counts, ['total', 'passed', 'failed', 'errored']);
    if (Array.isArray(item.per_model_usage))
      for (const row of item.per_model_usage) exact(row, ['invocation_count', ...tokenCounts]);
    if (Array.isArray(item.per_testing_criteria_results))
      for (const row of item.per_testing_criteria_results) exact(row, ['passed', 'failed']);
  }
  return data;
}

function explicitHeaders(client, forbidden) {
  const defaults = client._options?.defaultHeaders;
  if (!defaults) return true;
  let names;
  if (defaults instanceof Headers || defaults instanceof Map) names = [...defaults.keys(), ...Object.keys(defaults)];
  else if (Array.isArray(defaults)) names = defaults.map(row => row[0]);
  else if (typeof defaults[Symbol.iterator] === 'function') return false;
  else {
    names = Object.keys(defaults);
    // The SDK can merge environment headers into a nullable header set.
    if (defaults.values instanceof Headers) {
      names.push(...defaults.values.keys());
      if (defaults.nulls instanceof Set) names.push(...defaults.nulls);
    }
  }
  return names.every(name => typeof name === 'string' && !forbidden.includes(name.toLowerCase()));
}

// All three helpers are distributed separately. Only instrument a private
// SDK instance. Check the final headers after asynchronous authentication.
function guardOperationHeaders(scoped) {
  function checkDefaults() {
    if (!explicitHeaders(scoped, ['idempotency-key', 'x-stainless-retry-count'])) {
      throw new TypeError('Remove default operation headers before writing');
    }
  }
  checkDefaults();
  if (typeof scoped.buildHeaders === 'function') {
    // The SDK merges fetchOptions after buildHeaders on this private copy.
    scoped.fetchOptions = {...scoped.fetchOptions};
    const build = scoped.buildHeaders.bind(scoped);
    scoped.buildHeaders = async args => {
      // The SDK also accepts a nullable header set for generated methods.
      const supplied = args.options.headers ?? {};
      const fields = supplied.values instanceof Headers ? supplied.values : supplied;
      const pairs = fields instanceof Headers || fields instanceof Map || Array.isArray(fields)
        ? [...fields] : Object.entries(fields);
      const keys = pairs.filter(([name]) => name.toLowerCase() === 'idempotency-key')
        .flatMap(([,value]) => value ?? []);
      const headers = await build(args);
      checkDefaults();
      if (headers.get('x-stainless-retry-count') !== '0' ||
          keys.length > 1 || headers.get('idempotency-key') !== (keys[0] ?? null)) {
        throw new TypeError('Unexpected SDK operation headers');
      }
      return headers;
    };
  }
  return scoped;
}

// These readers and the writer ship independently. SDK 6 copies a cached
// key over a provider. SDK 7 copies the original key over a rotated one.
function requestCopyOptions(client) {
  const options = {maxRetries:0};
  const initial = client._options?.apiKey;
  if (typeof initial === 'function') options.apiKey = initial;
  else if (typeof initial === 'string' && !client._options.workloadIdentity && !client._provider) {
    const current = client.apiKey;
    if (typeof current !== 'string' || !current) throw new TypeError('Expected a current SDK API key');
    options.apiKey = current;
  }
  return options;
}

function operationClient(client) {
  if (typeof client.buildHeaders !== 'function') return guardOperationHeaders(client);
  const scoped = client.withOptions?.(requestCopyOptions(client));
  if (!scoped || scoped === client || typeof scoped.buildHeaders !== 'function') {
    throw new TypeError('Expected a private SDK request client');
  }
  return guardOperationHeaders(scoped);
}

// Only a marked lookup may leave this helper, including on legacy SDKs.
export async function recoverEvalWrite(client, target, request, {key, capabilities, signal} = {}) {
  const match = isString(target) && /^\/v1\/evals(?:\/(eval_[a-zA-Z0-9_-]{1,123})(\/runs)?)?$/.exec(target);
  if (!match || !record(request) || Object.hasOwn(request, 'q4t_replay_only') ||
      !isString(key) || !/^[!-+\--~]{1,255}$/.test(key)) {
    throw new TypeError('Invalid Evals write lookup');
  }
  const [, parent, runs] = match;
  const route = '/v1/evals' + (parent ? '/{eval_id}' : '') + (runs ?? '');
  const info = capabilities?.evals?.write_receipts;
  if (info?.header !== 'Idempotency-Key' || info.lookup_field !== 'q4t_replay_only' ||
      info.lookup_value !== true || info.match !== 'same_client_key_target_and_body' ||
      info.replay !== 'current_resource' || info.missing_receipt !== 'stored_write_outcome_unknown' ||
      !Array.isArray(info.post_paths) || !info.post_paths.includes(route)) {
    throw new TypeError('Evals write lookup is unavailable');
  }
  // Snapshot JSON before adding the marker. A custom toJSON must never be
  // able to strip the lookup flag when the SDK serializes its body.
  const original = JSON.parse(JSON.stringify(request));
  if (!record(original) || Object.hasOwn(original, 'q4t_replay_only')) {
    throw new TypeError('Invalid Evals write lookup');
  }
  const path = target.slice(3);
  const originalClient = client;
  client = operationClient(client);
  if (/[?#]/.test(client.baseURL ?? '') ||
      (typeof client.buildURL === 'function' && /[?#]/.test(client.buildURL(path, {}))) ||
      ['method', 'headers', 'body', 'signal'].some(key => Object.hasOwn(client.fetchOptions ?? {}, key))) {
    throw new TypeError('Unexpected SDK override on Evals lookup');
  }
  if (client !== originalClient && client._options?.defaultQuery) {
    client._options = {...client._options, defaultQuery:{}};
  }
  const options = {
    headers: {'Idempotency-Key': key}, maxRetries: 0, signal, fetchOptions: {redirect: 'error'},
    body: {...original, q4t_replay_only: true},
  };
  // A workload-identity 401 replay has a separate retry budget.
  if (client._workloadIdentityAuth != null)
    options.__metadata = {workloadIdentityTokenRefreshed:true};
  const response = await client.post(path, options).asResponse();
  const result = checkedResource(runs ? 'eval.run' : 'eval', await readEvalJSON(response));
  if (runs) {
    expect(/^evalrun_[a-zA-Z0-9_-]{1,120}$/.test(result.id), 'id');
    expect(result.eval_id === parent, 'eval_id');
  } else {
    expect(/^eval_[a-zA-Z0-9_-]{1,123}$/.test(result.id) && (!parent || result.id === parent), 'id');
  }
  return result;
}

function requestedParent(url) {
  if (!url) return;
  const path = url.pathname.replace(/\/+$/, '');
  const match = /\/evals\/([^/]+)\/runs(?:\/([^/]+)\/output_items)?$/.exec(path);
  if (match) return match.slice(1).filter(Boolean).map(decodeURIComponent);
  if (path.endsWith('/evals')) return [];
}

function parentIds(kind, value) {
  if (kind === 'eval') return [];
  expect(isString(value.eval_id) && value.eval_id.length, 'eval_id');
  if (kind === 'eval.run') return [value.eval_id];
  expect(isString(value.run_id) && value.run_id.length, 'run_id');
  return [value.eval_id, value.run_id];
}

function pageHistory(kind, start) {
  expect(['eval', 'eval.run', 'eval.run.output_item'].includes(kind), 'object');
  const parent = record(start) ? parentIds(kind, start) : undefined;
  const after = parent ? start.after : start;
  expect(after === undefined || isString(after), 'after');
  return {parent, after, seen: new Set(after ? [after] : [])};
}

function bindParent(history, parent) {
  history.parent ??= parent;
  expect(parent.length === history.parent.length, 'object');
  for (const [index, id] of parent.entries()) {
    expect(id === history.parent[index], index ? 'run_id' : 'eval_id');
  }
}

async function checkedPage(kind, request, history) {
  const response = await request.asResponse();
  const page = await readEvalJSON(response, true);
  expect(record(page) && page.object === 'list', 'object');
  expect(Array.isArray(page.data), 'data');
  expect(typeof page.has_more === 'boolean', 'has_more');
  // Bind an explicit scope, the actual URL (when exposed by fetch), and the
  // records to the same collection for the lifetime of this traversal.
  const options = (await request.responsePromise)?.options;
  const original = options?.path && requestedParent({pathname:options.path.split('?')[0]});
  if (original) bindParent(history, original);
  const url = response.url ? new URL(response.url) : undefined;
  const requested = requestedParent(url);
  if (requested) bindParent(history, requested);
  const cursor = options?.query?.after;
  const returned = url?.searchParams.getAll('after');
  if (cursor != null) expect(isString(cursor), 'after');
  if (returned) {
    expect(returned.length <= 1, 'after');
    if (cursor != null) expect(returned[0] === cursor, 'after');
  }
  const after = cursor ?? returned?.[0];
  if ((url || original) && history.after) expect(after === history.after, 'after');
  const {seen} = history;
  if (after) seen.add(after);
  for (const item of page.data) {
    checkedResource(kind, item);
    bindParent(history, parentIds(kind, item));
    expect(!seen.has(item.id), item.id === page.last_id ? 'last_id' : 'id');
    seen.add(item.id);
    if (kind === 'eval.run.output_item') {
      // q4t commits one output per source row. The numeric index and the
      // string record ID cannot collide in the same Set.
      expect(isCount(item.datasource_item_id) && !seen.has(item.datasource_item_id), 'datasource_item_id');
      seen.add(item.datasource_item_id);
    }
  }
  expect(page.first_id === (page.data.at(0)?.id ?? ''), 'first_id');
  expect(page.last_id === (page.data.at(-1)?.id ?? ''), 'last_id');
  expect(page.data.length > 0 || !page.has_more, 'has_more');
  return page;
}

export async function readEvalPage(kind, request, start) {
  return checkedPage(kind, request, pageHistory(kind, start));
}

export async function* iterEvalPages(kind, list, start) {
  const history = pageHistory(kind, start);
  for (;;) {
    const page = await checkedPage(kind, list(history.after), history);
    const more = page.has_more;
    history.after = page.last_id;
    yield page;
    if (!more) return;
  }
}
