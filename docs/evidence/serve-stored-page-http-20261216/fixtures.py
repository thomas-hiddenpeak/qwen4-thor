"""Opaque IDs from two prior native runs. Test the requested slice separately."""
from copy import deepcopy
from pathlib import Path
from urllib.parse import parse_qsl
import gzip
import json

ROOT = next(p for p in Path(__file__).resolve().parents if (p/'.git').exists())
E = ROOT/'docs/evidence'
MIXED = E/'serve-chat-mixed-history-20261212/http.json.gz'
PAGED = E/'serve-chat-storage-20261109/sdk-03/native/pagination/requests.jsonl'


def request(path, body):
    route, params = path.split('?')
    opts = dict(parse_qsl(params))
    opts['limit'] = int(opts['limit'])
    return route.split('/')[4], opts, json.loads(body)


def samples():
    native = json.loads(gzip.decompress(MIXED.read_bytes()))
    a, q, first = request(native[3]['path'], native[3]['body'])
    a2, tail, last = request(native[4]['path'], native[4]['body'])
    assert a == a2 and q == {'limit': 2} and tail['after'] == first['last_id']
    yield 'mixed-first', a, q, first, True
    yield 'mixed-last', a, tail, last, True
    other = []
    for line in PAGED.read_text().splitlines():
        r = json.loads(line)
        if '/messages?' in r['target'] and json.loads(r['response']).get('object') == 'list':
            other.append(request(r['target'], r['response']))
    assert len(other) == 5 and all(b != a for b, _, _ in other)
    for i, (b, opts, page) in enumerate(other):
        yield 'native-' + str(i), b, opts, page, True

    rows = first['data'] + last['data']
    assert len(rows) == 6
    def page(indices, more):
        data = [deepcopy(rows[i]) for i in indices]
        return dict(object='list', data=data, first_id=data[0]['id'] if data else None,
                    last_id=data[-1]['id'] if data else None, has_more=more)
    def after(i, **kw):
        return dict(after=rows[i]['id'], **kw)
    yield 'entire', a, {}, page(range(6), False), True
    yield 'reverse', a, dict(order='desc'), page(range(5,-1,-1), False), True
    yield 'reverse-tail', a, after(2,order='desc'), page([1,0], False), True
    yield 'asc-end', a, after(5), page([], False), True
    yield 'desc-end', a, after(0,order='desc'), page([], False), True
    yield 'other-completion', a, dict(limit=1), other[0][2], False
    yield 'wrong-owner-after', a, dict(limit=2,after=other[0][2]['last_id']), first, False
    yield 'repeat-first', a, after(1,limit=2), first, False
    yield 'skip-next', a, tail, page([3,4,5], False), False
    yield 'skip-start', a, {}, last, False
    yield 'duplicate-inner', a, {}, page([0,1,1,3,4,5], False), False
    yield 'swapped-inner', a, {}, page([0,2,1,3,4,5], False), False
    yield 'exceeds-limit', a, dict(limit=1), first, False
    yield 'short-more', a, {}, first, False
    yield 'reversed', a, dict(order='desc'), page([0,1,2], False), False
    yield 'reverse-gap', a, after(5,order='desc',limit=2), page([3,2], True), False
    yield 'reverse-missing', a, after(2,order='desc'), page([], False), False
    yield 'reverse-early-end', a, dict(order='desc',limit=2), page([5,4], False), False
    yield 'reverse-false-next', a, after(2,order='desc',limit=2), page([1,0], True), False
    yield 'duplicate-field', a, q, first, False
    yield 'duplicate-payload', a, q, first, False


def encoded(name, page):
    body = json.dumps(page, ensure_ascii=False, separators=(',', ':'))
    if name == 'duplicate-field':
        return '{"has_more":false,' + body[1:]
    if name == 'duplicate-payload':
        assert '"id":' in body
        return body.replace('"id":','"id":"chatmsg_previous","id":',1)
    return body


def counted():
    mixed = list(samples())
    _, key, q, first, _ = mixed[0]
    _, _, after, last, _ = mixed[1]
    yield 'asc-counted', key, q, first, True
    yield 'asc-counted-after', key, after, last, True
    # Changing the last flag of a full page alone cannot be detected
    # from ascending positions without the original total.
    yield 'asc-short', key, q, dict(first, has_more=False), False
    yield 'asc-short-after', key, after, dict(last, data=last['data'][:-1],
          last_id=last['data'][-2]['id']), False
    reverse = next(p for name, _, _, p, _ in mixed if name == 'reverse')
    yield 'desc-counted', key, dict(order='desc'), reverse, True
    yield 'desc-extra', key, dict(extra_query=dict(order='desc')), reverse, True
    yield 'desc-head-missing', key, dict(order='desc'), dict(reverse,
          data=reverse['data'][1:],first_id=reverse['data'][1]['id']), False
    yield 'empty-early', key, {}, dict(object='list', data=[],
          first_id=None, last_id=None, has_more=False), False
