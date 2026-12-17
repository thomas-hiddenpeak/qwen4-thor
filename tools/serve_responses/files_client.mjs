// Consume raw pages so the SDK cannot infer a continuation from the last row.
const identity = value => typeof value === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(value);

function decodePage(source) {
  // JSON.parse validates syntax but collapses repeated object members.
  // In valid JSON each unquoted colon denotes one member. Comparing the
  // counts also catches equivalent escaped names and nested duplicates.
  let members = 0;
  const page = JSON.parse(source, (_, value) => {
    if (value !== null && typeof value === 'object' && !Array.isArray(value))
      members += Object.keys(value).length;
    return value;
  });
  let quoted = false;
  for (let i = 0; i < source.length; ++i) {
    if (quoted && source[i] === '\\') ++i;
    else if (source[i] === '"') quoted = !quoted;
    else if (!quoted && source[i] === ':') --members;
  }
  if (members !== 0) throw new TypeError('Duplicate Files JSON key');
  return page;
}

async function readPage(response, limit) {
  const media = response.headers.get('content-type');
  if (response.status !== 200 || response.headers.has('content-range') ||
      !media || media.includes(',') || media.split(';')[0].trim().toLowerCase() !== 'application/json') {
    await response.body?.cancel();
    throw new TypeError('Expected a complete Files JSON page');
  }
  // Allow for six-byte escapes in a native filename of up to 1024 bytes.
  let remaining = 65536 + 8192 * limit;
  const decoder = new TextDecoder('utf-8', {fatal: true, ignoreBOM: true});
  let source = '';
  for await (const chunk of response.body) {
    if (chunk.byteLength > remaining) throw new TypeError('Files page exceeds byte limit');
    remaining -= chunk.byteLength;
    source += decoder.decode(chunk, {stream: true});
  }
  return decodePage(source + decoder.decode());
}

function check(page, query, seen, previous) {
  if (page?.object !== 'list' || typeof page.has_more !== 'boolean' ||
      !Array.isArray(page.data) || page.data.length > query.limit)
    throw new TypeError('Invalid Files page');
  const rows = page.data;
  for (const row of rows) {
    if (row?.object !== 'file' || !identity(row.id) || seen.has(row.id) ||
        !Number.isSafeInteger(row.created_at) || row.created_at < 0 ||
        typeof row.purpose !== 'string' ||
        (query.purpose !== undefined && row.purpose !== query.purpose))
      throw new TypeError('Invalid, repeated or unrequested file');
    if (previous) {
      const increasing = row.created_at === previous.time ?
        row.id > previous.id : row.created_at > previous.time;
      if (increasing !== (query.order === 'asc')) throw new TypeError('Files page out of order');
    }
    previous = {time: row.created_at, id: row.id};
    seen.add(row.id);
  }
  if (page.first_id !== (rows[0]?.id ?? '') || page.last_id !== (rows.at(-1)?.id ?? '') ||
      (!rows.length && page.has_more)) throw new TypeError('Invalid Files page cursors');
  return previous;
}

/** Yield q4t Files pages without retrying the same over-budget request. */
export async function* iterFilePages(client, options = {}) {
  const {limit = 10000, order = 'desc', purpose, after, signal} = options;
  if (!Number.isInteger(limit) || limit < 1 || limit > 10000 ||
      !['asc', 'desc'].includes(order) || (after !== undefined && !identity(after)) ||
      (purpose !== undefined && typeof purpose !== 'string'))
    throw new TypeError('Invalid Files page options');
  const query = {limit, order};
  if (purpose !== undefined) query.purpose = purpose;
  if (after !== undefined) query.after = after;
  const seen = new Set(after === undefined ? [] : [after]);
  let previous;
  for (;;) {
    signal?.throwIfAborted();
    let response;
    try {
      response = await client.files.list({...query}, {maxRetries: 0, signal}).asResponse();
    } catch (error) {
      if (error?.status !== 503 || error.code !== 'file_list_memory_exhausted' ||
          error.headers?.get('x-should-retry') === 'false' || query.limit === 1) throw error;
      // At most five reductions per traversal, including from 10,000.
      query.limit = Math.min(16, Math.floor(query.limit / 2));
      continue;
    }
    const page = await readPage(response, query.limit);
    previous = check(page, query, seen, previous);
    const more = page.has_more;
    if (more) query.after = page.last_id;
    yield page;
    if (!more) return;
  }
}
