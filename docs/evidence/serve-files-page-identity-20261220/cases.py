"""Native pages and refusals plus controlled changes to the sort key."""
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
WIRE = json.load(gzip.open(HERE.parent/'serve-file-list-memory-20261217/wire.json.gz'))
ROW = json.loads(WIRE['first.wire'])['data'][0]
CAPACITY = [503, WIRE['refused.wire']]
EMPTY = [200, WIRE['peer.wire']]
DENIED = [401, None]
QUERY = dict(limit=8, order='asc', purpose=ROW['purpose'])


def page(name, token, more=True):
    row = dict(ROW, id=name, created_at='TOKEN')
    raw = json.dumps(dict(object='list', data=[row], has_more=more, first_id=name, last_id=name))
    assert raw.count('"TOKEN"') == 1
    return [200, raw.replace('"TOKEN"', token)]


def cases():
    rows = []

    def add(name, plan, outcome, seen, query=QUERY):
        rows.append(dict(name=name, query=query, plan=plan, outcome=outcome, seen=seen))

    first = page('file_a', '0')
    add('first', [DENIED], 'denial-1', [])
    add('resume', [DENIED], 'denial-1', [], dict(QUERY, after='file_saved'))
    add('next', [first, DENIED], 'denial-2', ['file_a'])
    add('reduce', [first, CAPACITY, DENIED], 'denial-3', ['file_a'])
    add('resume-reduce', [CAPACITY, DENIED], 'denial-2', [], dict(QUERY, after='file_saved'))
    add('native', [[200, WIRE['first.wire']], EMPTY], 'done', [ROW['id'], ''])
    add('smaller', [first, CAPACITY, page('file_b','1',False)], 'done', ['file_a','file_b'])
    add('duplicate', [first, page('file_a','1')], 'rejected', ['file_a'])
    add('out-of-order', [page('file_a','2'), page('file_b','1')], 'rejected', ['file_a'])
    stamp = str(ROW['created_at'])
    for name, value in [('ordinary',stamp), ('decimal',stamp+'.0'), ('exponent',stamp+'0e-1'),
                        ('max','9007199254740991'), ('max-float','9007199254740991.00'),
                        ('zero','-0.0'), ('zero-exp','0e-400')]:
        add(name, [first, page('file_b',value), EMPTY], 'done', ['file_a','file_b',''])
    for name, value in [('rounded',stamp+'.000000001'), ('underflow','1e-400'), ('negative-tiny','-1e-400'),
                        ('unsafe','9007199254740992'), ('fraction','1.5'), ('boolean','true'),
                        ('string','"2"'), ('null','null'), ('negative','-1'), ('max-round','9007199254740990.9'),
                        ('scaled-rounded',stamp+'0000000001e-10')]:
        add(name, [first, page('file_b',value), EMPTY], 'rejected', ['file_a'])
    return rows
