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

function checkedResource(kind, value) {
  expect(record(value) && value.object === kind, 'object');
  expect(typeof value.id === 'string' && value.id.length > 0, 'id');
  if (kind === 'eval.run.output_item') {
    expect(record(value.sample), 'sample');
    checkedError(value.sample.error, 'sample.error');
    return value;
  }
  expect(kind === 'eval' || kind === 'eval.run', 'object');
  expect(value.metadata === null || (record(value.metadata) &&
    Object.values(value.metadata).every(v => typeof v === 'string')), 'metadata');
  if (kind === 'eval.run') {
    checkedError(value.error, 'error');
    for (const key of ['model', 'name']) {
      expect(value[key] === null || typeof value[key] === 'string', key);
    }
    for (const key of ['per_model_usage', 'per_testing_criteria_results']) {
      expect(value[key] === null || Array.isArray(value[key]), key);
    }
  }
  return value;
}

export async function readEvalResource(kind, request) {
  const response = await request.asResponse();
  return checkedResource(kind, await response.json());
}

export async function readEvalPage(kind, request) {
  expect(['eval', 'eval.run', 'eval.run.output_item'].includes(kind), 'object');
  const response = await request.asResponse();
  const page = await response.json();
  expect(record(page) && page.object === 'list', 'object');
  expect(Array.isArray(page.data), 'data');
  expect(typeof page.has_more === 'boolean', 'has_more');
  for (const item of page.data) checkedResource(kind, item);
  expect(page.first_id === (page.data.at(0)?.id ?? ''), 'first_id');
  expect(page.last_id === (page.data.at(-1)?.id ?? ''), 'last_id');
  expect(page.data.length > 0 || !page.has_more, 'has_more');
  return page;
}

export async function* iterEvalPages(kind, list, after) {
  const seen = new Set(after === undefined ? [] : [after]);
  for (;;) {
    const page = await readEvalPage(kind, list(after));
    if (page.data.length) {
      expect(!seen.has(page.last_id), 'last_id');
      seen.add(page.last_id);
    }
    yield page;
    if (!page.has_more) return;
    after = page.last_id;
  }
}
