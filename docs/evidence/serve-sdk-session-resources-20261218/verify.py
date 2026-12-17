"""Bind the SDK sessions to the measured responses and both loopback captures."""
import base64
from collections import Counter
import csv
import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
from calls import CALLS
from tools.serve_audit import stored_write_matrix as matrix


def read(name):
    return json.loads(gzip.decompress((HERE/name).read_bytes()))


def forwarding(routes, clients):
    probes = read('gateways.json.gz')
    binaries = {
        'native': matrix.bound_record(matrix.EVIDENCE, matrix.BROWSER, 'ingress.json.gz')['binary'],
        'optional': matrix.bound_record(matrix.EVIDENCE, 'serve-gateway-write-headers-20261218',
                                        'thor.json')['optional'],
    }
    assert probes.keys() == binaries.keys()
    for mode, probe in probes.items():
        assert probe['binary'] == binaries[mode] and probe['closed'] is True
        assert probe['clients'].keys() == {'python-3.55.1', 'node-7.47.0'}
        for sdk, client in probe['clients'].items():
            captured = {r['index']:r['attempts'][1] for r in clients[sdk]['reports']['async']}
            indexes = (0, 6, 9, 14, 15, 18, 19, 20)
            assert client['reports'] == [[i,409,matrix.UNKNOWN,['false']] for i in indexes]
            expected = [dict(path=routes[i]['uri'], count=['1'], beta=[], media=captured[i]['media'],
                             sha256=sha256(base64.b64decode(captured[i]['body'])).hexdigest())
                        for i in indexes]
            assert client['upstream'] == expected


def validate():
    observed = read('resources.json.gz')
    assert observed['calls'] == json.loads(json.dumps(CALLS))
    routes = matrix.bound_record(matrix.EVIDENCE, matrix.SESSION_WRITES, 'routes.json')
    wire = matrix.bound_record(matrix.EVIDENCE, matrix.SESSION_WRITES, 'wire.json.gz')
    for i, route in enumerate(routes):
        key = 'guard-'+str(i)
        assert json.loads(wire[key+'.wire'])['error']['code'] == matrix.UNKNOWN
        if route['method']=='POST':
            assert wire[key+'.request'] == '{}'
    table = matrix.with_session_resources(observed=observed, lookups=read('lookups.json.gz'))
    assert table.encode() == (HERE/'matrix.csv').read_bytes()
    rows = list(csv.DictReader(io.StringIO(table)))
    assert len(rows) == 2744
    added = rows[2297:2494]
    assert Counter(r['source'] for r in added) == {'offline_variant':127, 'offline_sdk':70}
    assert Counter(r['format'] for r in added) == {'empty':65, 'json':105, 'multipart':18, 'sdp':9}
    assert all(r['evidence']==HERE.name and r['sdk_access']=='resource' for r in added)
    assert len({(r['method'],r['path'],r['sdk']) for r in rows if r['method']!='GET'}) == 110*6
    assert len({(r['method'],r['path']) for r in added}) == 26
    assert Counter(r['outcome'] for r in rows[2494:]) == {
        '200/ok':160, '409/stored_write_outcome_unknown':50,
        '409/idempotency_key_conflict':20, '409/stored_result_unavailable':20}
    assert all(r['evidence']==HERE.name and r['sdk_access']=='resource' and
               r['source']=='offline_sdk' and r['http_attempts']=='1' for r in rows[2494:])
    with (matrix.EVIDENCE/matrix.METHODS).open(newline='') as source:
        index = {(r['method'], '/v1'+r['path'], r['sdk']) for r in csv.DictReader(source)
                 if r['sdk_access']=='resource'}
    writes = {(r['method'], r['path'], r['sdk']) for r in rows if r['method']!='GET'}
    public = {(r['method'], r['path'], r['sdk']) for r in rows
              if r['method']!='GET' and r['sdk_access']=='resource'}
    assert public == writes & index and len(public)==479
    forwarding(routes, observed['clients'])
    tests = (HERE/'contracts.log').read_text()
    assert 'Ran 35 tests in' in tests and tests.rstrip().endswith('OK')
    print('Verified 197 offline SDK attempts after lost replies, 250 receipt lookups and 32 CPU gateway forwards.')


if __name__ == '__main__':
    validate()
