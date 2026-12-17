"""Verify request identities, prior results, error locations and reader observations."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import gzip
import json
import sys

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path[:0] = [str(here), str(root)]
from cases import bodies, digest, identity, prior
from compare import variants
from business import project
from sdk_cases import payload, samples
from tools.ci.client_handoff import FILES


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == '.gz' else raw)


def verify():
    data = read(here/'observations.json.gz')
    unit = read(prior/'unit.json.gz')
    assert data['native_probe'] == unit['link']['probe_sha256']
    assert data['replay'] == read(here.parent/'serve-inline-tool-pairing-20261217/observations.json.gz')['decisions']
    assert len(data['replay']) == 1284
    base, real = bodies(), project()
    assert len(base) == 137 and len(real) == 8
    assert len({identity(r) for r in [*base.values(), *real.values()]}) == 145
    assert len(unit['after']) == 144
    for k, saved in unit['after'].items():
        assert saved['body'] == digest(base[k.split('/',1)[1]])
        assert data['native']['public/'+k] == dict(saved,request=identity(dict(
            body=base[k.split('/',1)[1]],beta=False,count=k.startswith('count/'))))
    for tasks, native, current in [(dict(variants()),'native','after'),
                                   (dict(variants(project)),'project-native','project-companion')]:
        counts = Counter()
        assert tasks.keys() == data[native].keys() == data[current].keys()
        for k, row in tasks.items():
            expected, got = data[native][k], data[current][k]
            assert got['request'] == expected['request'] == identity(row)
            ok = got['accepted']
            assert ok is expected['accepted'] and expected['status'] == (200 if ok else 400), k
            if ok:
                assert got['path'] == [] and expected['param'] == expected['code'] == ''
            else:
                field, index, part = got['path']
                assert [field, part] == ['input','output']
                assert expected['param'] == f'input[{index}].output'
                assert expected['code'] == 'invalid_tool_output'
            counts[ok] += 1
            if current == 'after':
                assert data['before'][k] == dict(request=got['request'],accepted=True,path=[])
            else:
                assert ok is ('/ok-' in k or k.endswith('-changed'))
        assert counts == ({True:264,False:284} if current=='after' else {True:20,False:12})
    assert data['before'].keys() == data['after'].keys()
    meta = read(here/'readback.json')
    prev = read(here.parent/'serve-stored-write-client-20261217/readback.json')
    assert meta['previous_archive_sha256'] == prev['final_archive_sha256']
    assert data['archive'] == meta['final_archive_sha256'] != meta['previous_archive_sha256']
    assert meta['files'] == {k:sha256((root/k).read_bytes()).hexdigest() for k in FILES}
    assert [k for k in FILES if prev['files'][k] != meta['files'][k]] == meta['changed'] == [FILES[-1]]
    assert data['sdk_inputs'] == sha256(payload()).hexdigest()
    assert data['clients'].keys() == {'python-'+v for v in ('2.8.1','2.33.0','3.42.1','3.55.1')}
    for name, report in data['clients'].items():
        assert report['sdk'] == name
        assert len(report['cases']) == 12
        for rec,(mode,row) in zip(report['cases'], ((m,r) for m in ('sync','async') for r in samples()), strict=True):
            assert rec['mode'] == mode and rec['name'] == row['name']
            assert rec['sent'] == [['GET','/v1/responses/resp_a',flag,'0'] for flag in (False,True)]
            ok = row['name'] in ('tenth','one','large')
            assert rec['outcomes'] == ['ok' if ok else 'Function arguments differ from declaration']*2
    first = data['logs']['suite-test_stream_client.py.log']
    assert 'Invalid response format' in first and 'FAILED (errors=1)' in first
    for key, count in [('client-final.log',207),('suite-test_generation_schema.py.log',28),
                       ('suite-test_documents.py.log',12),('impact.log',32)]:
        log = data['logs'][key]
        assert f'Ran {count} tests' in log and log.strip().endswith('OK')
    print('PASS 580 output decisions, 1284 pairing regressions, 96 mock GETs, 279 tests')


if __name__ == '__main__':
    verify()
