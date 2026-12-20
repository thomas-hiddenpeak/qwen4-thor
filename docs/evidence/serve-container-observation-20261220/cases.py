"""Use actual successful native pages and synthetic changes to the same records."""
import json
from pathlib import Path


def cases():
    evidence = Path(__file__).resolve().parents[1]
    path = evidence / 'serve-container-expiry-20261220/tls.json'
    phases = json.loads(path.read_bytes())['phases']
    before, after = [phases[k]['events'][-1][-1] for k in ('candidate', 'reopened')]
    deleted = phases['original']['events'][0][-1]['id']
    first, second, *rest = before['data']
    assert first['created_at'] == second['created_at'] and first['id'] > second['id']
    target = second['id']
    cases = []

    def page(*rows, more=False):
        return dict(object='list', data=rows, first_id=rows[0]['id'] if rows else '',
                    last_id=rows[-1]['id'] if rows else '', has_more=more)

    def reply(value, status=200, **headers):
        return [status, value if isinstance(value, str) else json.dumps(value), headers]

    def add(name, plan, expected='reject', key=target, budget=10):
        if isinstance(expected, dict):
            expected = dict(id=key, state=expected['status'], created_at=expected['created_at'],
                            last_active_at=expected['last_active_at'])
        elif expected == 'not_seen':
            expected = dict(id=key, state='not_seen')
        cases.append(dict(name=name, plan=plan, expected=expected, key=key, budget=budget))

    add('native', [reply(before)], second)
    add('native-deleted', [reply(after)], 'not_seen', deleted)
    add('empty', [reply(page())], 'not_seen')
    front = reply(page(dict(first, name=second['name']), more=True))
    add('same-name', [front, reply(page(second))], second)
    expired = dict(second, status='expired')
    add('expired', [reply(page(expired))], expired)
    add('early', [reply(page(first, second, more=True))], second)
    add('same-name-other-id', [reply(page(dict(first, name=second['name'])))], 'not_seen')
    add('not-seen', [front, reply(page(*rest))], 'not_seen')
    add('budget', [front], budget=1)
    add('missing-page', [front, reply(page())])
    add('duplicate', [front, reply(page(dict(first, created_at=1)))])
    add('newer', [front, reply(page(dict(second, created_at=first['created_at'] + 1,
                                        last_active_at=first['created_at'] + 1)))])
    add('tie-inversion', [reply(page(second, first))])
    add('bad-tail', [reply(page(second, dict(rest[0], object='file')))])
    for name, changed in [('head', dict(first_id=target)), ('cursor', dict(last_id=target)),
                          ('more', dict(has_more=0)), ('kind', dict(object='page'))]:
        add(name, [reply(dict(before, **changed))])
    add('empty-more', [reply(page(more=True))])
    for name, changed in [('status', dict(status='completed')), ('bad-id', dict(id=target + '/x')),
                          ('negative', dict(created_at=-1)), ('missing', dict(last_active_at=None)),
                          ('earlier', dict(last_active_at=1)), ('unsafe', dict(last_active_at=2**53))]:
        add(name, [reply(page(dict(second, **changed)))])
    encoded = json.dumps(page(second))
    for name in ('created_at', 'last_active_at'):
        token = f'"{name}": {second[name]}'
        add(name + '-rounding', [reply(encoded.replace(token, token + '.00000001'))])
        add(name + '-whole', [reply(encoded.replace(token, token + '.0'))], second)
    add('duplicate-key', [reply(encoded.replace('"object": "container"', '"object":"file","obj\\u0065ct":"container"'))])
    add('truncated', [reply(before, **{'content-length': '5'})])
    add('partial', [reply(before, 206)])
    for code in (401, 429, 503, 0, 307):
        status = str(code) if code else 'lost'
        error = reply(dict(error={'message': 'stop'}), code, location='/v1/containers/' + target)
        add(status, [error], status)
        add(status + '-next', [front, error], status)
    for label, bad in [('path', target + '/files'), ('newline', target + '\n'), ('none', None)]:
        add(label, [], key=bad)
    for limit in (0, -1, True, 1001):
        add('budget-' + str(limit), [], budget=limit)
    return cases
