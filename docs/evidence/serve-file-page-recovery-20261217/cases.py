"""Common fixtures for the official Python and Node SDKs. All transports are offline."""
import gzip
import json
from pathlib import Path


def cases(source):
    wire = json.loads(gzip.decompress(Path(source).read_bytes()))
    pages = {k[:-5]: json.loads(v) for k, v in wire.items() if k.endswith('.wire')}
    items = pages['original']['data']
    owners = [r for r in items if r['purpose'] == 'user_data']
    cursor = items[0]['id']
    assert len(owners) == 39 and len(items) == 40
    out = {}

    def page(rows, more=False):
        return dict(object='list', data=rows, has_more=more,
                    first_id=rows[0]['id'] if rows else '', last_id=rows[-1]['id'] if rows else '')

    def add(name, options, steps, result='complete', *, yielded=None, **extra):
        calls, success = [], []
        query = dict(limit=10000, order='desc') | options
        for step in steps:
            status, body = step if isinstance(step, tuple) else (200, step)
            calls.append(dict(query={k: str(v) for k, v in query.items()}, status=status, body=body))
            if status == 200:
                success.append(body)
                query['after'] = body.get('last_id')
            elif status == 503 and not extra.get('raw'):
                query['limit'] = min(16, query['limit'] // 2)
        out[name] = dict(options=options, calls=calls, result=result,
                         expected=success if yielded is None else success[:yielded], **extra)

    refused = 503, pages['refused']
    add('full', {}, [pages['original']])
    add('empty', {}, [pages['peer']])
    add('filtered', dict(purpose='evals'), [pages['filtered']])
    add('resume', dict(limit=4, after=cursor), [refused, pages['later']], 'stop')
    add('foreign', dict(limit=2, after=cursor), [(404, pages['foreign'])], 'object_not_found')
    add('no_more_room', {}, [refused] * 6, 'file_list_memory_exhausted')
    add('explicit_stop', dict(limit=8), [refused], 'file_list_memory_exhausted', retry='false')
    for code in ['object_reply_memory_exhausted', 'body_capacity_exhausted']:
        add(code, {}, [(503, dict(error=dict(pages['refused']['error'], code=code)))], code)
    add('wrong_status', {}, [(429, pages['refused'])], 'file_list_memory_exhausted')
    add('raw_sdk', dict(limit=4), [refused] * 3, 'file_list_memory_exhausted', raw=True)
    # Synthetic page boundaries, using the captured records. Include equal
    # timestamps, an odd page size, a filter and caller mutation after yield.
    selected = owners[::-1][:9]
    add('middle', dict(limit=5, order='asc', purpose='user_data'),
        [page(selected[:5], True), refused, page(selected[5:7], True), page(selected[7:])],
        mutate=True)
    add('cancel', dict(limit=1), [pages['first']], 'cancel')
    one = pages['first']
    add('inflight', dict(limit=1), [one, (None, None)], 'interrupted', async_only=True)
    add('repeat', dict(limit=1), [one, one], 'invalid', yielded=1)
    add('echo', dict(after=cursor), [one], 'invalid', yielded=0)
    add('previous', dict(limit=2),
        [page(items[:2], True), page(items[2:4], True), page([dict(items[0], created_at=0)])],
        'invalid', yielded=2)
    add('order', dict(limit=1), [page(items[1:2], True), one], 'invalid', yielded=1)
    add('unfiltered', dict(purpose='evals'), [page(owners[:1])], 'invalid', yielded=0)
    add('oversize', dict(limit=1), [pages['later']], 'invalid', yielded=0)
    for name, bad in {
        'first_id': dict(one, first_id='wrong'),
        'last_id': dict(one, last_id='wrong'),
        'empty_more': dict(pages['peer'], has_more=True),
        'boolean': dict(one, has_more=1),
        'bad_id': page([dict(items[0], id='unsafe/cursor')]),
        'bad_created': page([dict(items[0], created_at=True)]),
        'bad_type': page([dict(items[0], object='upload')]),
    }.items():
        add(name, {}, [bad], 'invalid', yielded=0)
    add('not_json', {}, [one], 'invalid', yielded=0, media='text/plain')
    for name, options in [('limit0', dict(limit=0)), ('limit_bool', dict(limit=True)),
                          ('limit_large', dict(limit=10001)), ('cursor', dict(after='')),
                          ('bad_order', dict(order='up')), ('purpose', dict(purpose=False))]:
        add(name, options, [], 'invalid')
    return out
