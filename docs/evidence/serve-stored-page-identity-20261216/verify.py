"""Offline readback of official SDK transport traces and native Chat pages."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fixtures import counted, samples, encoded

OBS = json.loads(gzip.decompress((HERE / 'observations.json.gz').read_bytes()))
LABELS = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1'}


def verify():
    for phase in ('before', 'after', 'counted'):
        rows = list(counted() if phase == 'counted' else samples())
        valid = {name: ok for name, _, _, _, ok in rows}
        assert (len(valid), sum(valid.values())) == ((8, 4) if phase == 'counted' else (28, 12))
        assert set(OBS[phase]) == LABELS
        for label, record in OBS[phase].items():
            assert label == 'python-' + record['version']
            decisions = record['decisions']
            assert record['gets'] == len(valid) + 1 == len(decisions)
            assert decisions['unknown-id'] == 404
            for name, ok in valid.items():
                if ok or phase == 'before':
                    assert decisions[name] is True
                else:
                    error = decisions[name]
                    assert isinstance(error, str) and 'stored' in error
                    assert error.startswith('duplicate field') == (name in ('duplicate-field', 'duplicate-payload'))
    raw = list(samples())
    for total, entries in ((6, raw[:2]), (4, raw[2:6])):
        old = entries[0][1]
        index = 0
        prev = None
        for name, key, query, page, ok in entries:
            assert key == old and query.get('after') == prev and ok
            assert page['first_id'] == page['data'][0]['id']
            for row in page['data']:
                assert row['id'] == 'chatmsg_' + sha256(f'{key}:{index}'.encode()).hexdigest()
                index += 1
            prev = page['data'][-1]['id']
            assert prev == page['last_id'] and page['has_more'] == (index < total)
        assert index == total
    assert raw[5][3]['data'] == raw[6][3]['data']
    for name, _, _, page, _ in raw:
        body = encoded(name, page)
        assert json.loads(body) == page
        if name in ('duplicate-field', 'duplicate-payload'):
            assert len(body) > len(encoded('plain', page))
    assert OBS['wire-shape-counts'] == dict(stored_chat=14, stored_chat_deleted=1,
                                            stored_chat_list=5, stored_chat_messages=5)
    for name, n in [('test_contract.py', 8), ('test_stored_history.py', 13),
                    ('tools.ci.test_check_change', 28)]:
        result = OBS['logs'][name]
        assert result['code'] == 0 and result['log'].strip().endswith('OK')
        assert f'Ran {n} tests' in result['log']
    print('PASS 7 native pages, 4 SDKs, 116 prior + 152 current offline GETs, 49 tests.')


if __name__ == '__main__':
    verify()
