"""Verify the official reference and controlled native TCP captures from this directory."""
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def check(condition, label):
    if not condition:
        raise ValueError(label)


def main():
    summary = json.loads((HERE / 'receipt.json').read_bytes())
    for name, expected in summary['sha256'].items():
        check(hashlib.sha256((HERE / name).read_bytes()).hexdigest() == expected, name)
    cases = json.loads((ROOT / 'tests/fixtures/chatkit_browser_history_pages.json').read_bytes())
    reference = json.loads((HERE / 'reference.json').read_bytes())
    check(reference['cases'].keys() == cases.keys() and len(cases) == 9, 'official reads')
    before, after, fresh = [
        json.loads(gzip.decompress((HERE / name).read_bytes()))
        for name in ('before.http.json.gz', 'after.http.json.gz', 'fresh.http.json.gz')]
    check(before.keys() == after.keys() and len(after) == 15, 'capture inventory')
    for name, expected in cases.items():
        official = dict(reference['cases'][name])
        store = official.pop('store')
        check(official == expected, 'official reference ' + name)
        check(store['limit'] == expected['params'].get('limit', 20), 'store size ' + name)
        check(store['after'] == expected['params'].get('after'), 'store cursor ' + name)
        current = after[name]
        check(current['status'] == 200 and current['method'] == 'POST' and
              current['target'] == '/v1/chatkit', 'HTTP ' + name)
        check(current['body'] == dict(type=expected['operation'], params=expected['params']),
              'request ' + name)
        page = json.loads(current['response'])
        if expected['operation'] == 'threads.get_by_id':
            page = page['items']
        check([row['id'] for row in page['data']] == expected['ids'], 'identities ' + name)
        check(page['has_more'] == expected['has_more'] and page.get('after') == expected['after']
              and ('after' in page) == (expected['after'] is not None), 'cursor ' + name)
    for name in ('threads_101', 'thread_tail', 'threads_max', 'items_101', 'items_tail'):
        old = before[name]
        check(old['status'] == 400 and json.loads(old['response'])['error']['param'] == 'params.limit',
              'original page-size failure ' + name)
    check(len(json.loads(before['open_thread']['response'])['items']['data']) == 20,
          'original embedded page')
    leaked = json.loads(before['hidden_only']['response'])['data']
    check([item['type'] for item in leaked] == ['hidden_context_item', 'sdk_hidden_context'],
          'original controlled internal item fixture')
    tags = ('management_first', 'management_continuation')
    check(all(before[k]['status'] == 503 and after[k]['status'] == 200 for k in tags),
          'project list status')
    first, rest = [json.loads(after[k]['response']) for k in tags]
    ids = [f'ci_page_{i:03}' for i in range(103) if i not in (0, 1, 19, 100)]
    for page, expected in ((first, ids[:3]), (rest, ids[3:])):
        check([row['id'] for row in page['data']] == expected and
              (page['first_id'], page['last_id']) == (expected[0], expected[-1]),
              'project cursor sequence')
    check(first['has_more'] and not rest['has_more'], 'project terminal page')
    for name, status, code in [('management_ceiling', 400, 'invalid_request'),
                               ('owner_isolation', 404, 'object_not_found'),
                               ('invalid_session', 401, 'invalid_client_secret'),
                               ('noninteger_limit', 429, 'rate_limit_exceeded')]:
        row = after[name]
        check(row['status'] == status and json.loads(row['response'])['error']['code'] == code, name)
    check(set(fresh) == {'noninteger_limit'}, 'fresh countercheck inventory')
    row = fresh['noninteger_limit']
    check(row['status'] == 400 and json.loads(row['response'])['error']['param'] == 'params.limit',
          'fresh fractional limit')
    for role in ('before', 'after'):
        state = summary[role]
        check(state['stored_items'] == 103 and state['model_calls'] == state['outstanding_permits'] == 0,
              role + ' store and admission state')
    print('Verified nine official browser reads, project pagination and HTTP error boundaries.')


if __name__ == '__main__':
    main()
