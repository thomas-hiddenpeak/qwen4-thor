"""Verify resource method coverage and the two isolated zero-body forwarding checks."""
from collections import Counter
import csv
import gzip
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


def forwarding(routes):
    probes = read('gateways.json.gz')
    binaries = {
        'native': matrix.bound_record(matrix.EVIDENCE, matrix.REGISTRIES,
                                      'ingress.json.gz')['binary'],
        'optional': matrix.bound_record(matrix.EVIDENCE, 'serve-gateway-write-headers-20261218',
                                        'thor.json')['optional'],
    }
    assert probes.keys() == binaries.keys()
    for mode, probe in probes.items():
        assert probe['binary'] == binaries[mode] and probe['closed'] is True
        assert probe['clients'].keys() == {'python-3.42.1','python-3.55.1','node-7.47.0'}
        for sdk, client in probe['clients'].items():
            modes = ['sync','async'] if sdk.startswith('python-') else ['async']
            expected = []
            for index in (13,14,15):
                for status, count in [(503,[] if mode=='native' else ['0']), (409,['1'])]:
                    expected.append(dict(method='POST', path=routes[index]['uri'], beta=['agents=v1'],
                                         length=['0'], coding=[], status=status, count=count))
            assert client['upstream'] == expected * len(modes)
            assert client['reports'] == {k:[[409,matrix.UNKNOWN,['false']]]*3 for k in modes}


def validate():
    observed = read('resources.json.gz')
    assert observed['calls'] == json.loads(json.dumps(CALLS))
    routes = matrix.bound_record(matrix.EVIDENCE, matrix.REGISTRIES, 'routes.json')
    wire = matrix.bound_record(matrix.EVIDENCE, matrix.REGISTRIES, 'wire.json.gz')
    for i, route in enumerate(routes):
        key = 'guard-'+str(i)
        assert json.loads(wire[key+'.wire'])['error']['code'] == matrix.UNKNOWN
        if route['method']=='POST':
            assert wire[key+'.request'] == '{}'
    forwarding(routes)
    table = matrix.with_resources(observed=observed)
    assert table.encode() == (HERE/'matrix.csv').read_bytes()
    rows = list(csv.DictReader(io.StringIO(table)))
    assert len(rows) == 1825
    added = rows[1580:]
    assert Counter(r['source'] for r in added) == {'offline_variant':185, 'offline_sdk':60}
    assert all(r['evidence']==HERE.name and r['sdk_access']=='resource' for r in added)
    assert Counter(r['sdk_access'] for r in rows) == {'resource':835,'sdk_post':880,'sdk_delete':110}
    assert len({(r['method'],r['path'],r['sdk']) for r in rows if r['method']!='GET'}) == 63*6
    assert len({(r['method'],r['path']) for r in added}) == 36
    tests = (HERE/'contracts.log').read_text()
    assert 'Ran 21 tests in' in tests and tests.rstrip().endswith('OK')
    print('Verified 245 offline resource retries and 30 zero-body CPU gateway chains across 6 SDKs.')


if __name__ == '__main__':
    validate()
