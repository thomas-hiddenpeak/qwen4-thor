"""Verify every SDK outcome against the original response ID and event count."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from replay import MEMBERS, REG, ROLES, ROOT, digest, fixtures, read, sources


def verify(data):
    packages = read(REG / 'packages.json')
    assert data['packages'] == {role: packages[role]['manifest_sha256'] for role in ROLES}
    for role in ROLES:
        assert data['shipped'] == {name: packages[role]['client_files'][name] for name in MEMBERS[1:]}
    assert data['standalone'] == {name: digest(ROOT / name) for name in MEMBERS}
    assert data['archive'] == '1928948f7feae8a117c6c24c481406113cad63d1e0301afe0cf7bd46af88969f'
    rows = fixtures()
    assert data['payload'] == sha256(json.dumps(rows).encode()).hexdigest()
    last = {}
    for source, _, wire, _ in sources():
        events = [json.loads(s[6:]) for s in wire.splitlines() if s.startswith('data: ')]
        last[source] = (events[-1]['response']['status'], len(events) - 1)
    assert last == {'namespace-function': ('completed', 29), 'namespace-custom': ('completed', 11),
                    'truncated': ('incomplete', 2), 'primary': ('completed', 50), 'fallback': ('completed', 50)}
    versions = read(REG / 'project-stream-sdks.json')['sdks'].keys()
    assert len(versions) == 6 and set(data['results']) == {'standalone', 'rev788'}
    for group, reports in data['results'].items():
        assert reports.keys() == versions
        controls = rejected = invalid = lookups = 0
        for sdk, report in reports.items():
            family, version = sdk.split('-')
            assert report['version'] == version and report['cases'].keys() == rows.keys()
            for name, row in rows.items():
                source, case = name.split('/')
                modes = report['cases'][name]
                assert set(modes) == ({'node'} if family == 'node' else {'sync', 'asynchronous'})
                for mode, actual in modes.items():
                    status, position = last[source]
                    calls = ['POST']
                    if case in ('original', 'checkpoint', 'lookup'):
                        controls += 1
                    else:
                        invalid += 1
                        if group == 'standalone':
                            rejected += 1
                            status, position = 'rejected', 0
                        elif case in ('corrupt_prefix', 'bad_checkpoint'):
                            lookups += 1
                    if case == 'lookup' or (group == 'rev788' and case in ('corrupt_prefix', 'bad_checkpoint')):
                        calls.append('GET')
                        position = 1
                    expected = [status, row['id'], calls, position if row['cursor'] else None]
                    assert actual == expected, (group, sdk, name, mode, actual, expected)
        assert controls == 120 and invalid == 510
        assert (rejected, lookups) == ((510, 0) if group == 'standalone' else (0, 40))
    print('Six SDKs, both client versions: 120 controls preserved, 510 corrupt streams now rejected, '
          '40 invalid lookups avoided.')


if __name__ == '__main__':
    verify(json.loads(gzip.decompress((HERE / 'observed.json.gz').read_bytes())))
