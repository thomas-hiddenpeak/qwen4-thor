"""Offline verification of Chat identity decisions and the shared reader package."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from matrix import WIRES, scenarios


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def log(name):
    return gzip.decompress((HERE / (name + '.log.gz')).read_bytes())


def verify():
    prior = read(HERE.parent / 'serve-mcp-approval-correlation-20261216/readback.json')
    new = read(HERE / 'readback.json')
    assert prior['final_archive_sha256'] == new['previous_archive_sha256'] != new['final_archive_sha256']
    assert new['live_tool_requests'] == new['model_starts'] == 0
    assert new['recorded_wire_sha256'] == digest(WIRES)
    assert new['files'].keys() == prior['files'].keys() and len(new['files']) == 8
    changed = {'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs'}
    for name, value in new['files'].items():
        assert digest(ROOT/name) == value
        assert (name in changed) == (value != prior['files'][name])
    issued = read(HERE.parent / 'serve-responses-group-20261215/registration/packages.json')
    assert issued.keys() == new['packages'].keys() == {'primary', 'fallback'}
    for role, observed in new['packages'].items():
        assert observed['manifest_sha256'] == issued[role]['manifest_sha256']
        assert observed['client_files'].keys() == changed
        for name, value in observed['client_files'].items():
            assert issued[role]['client_files'][name] == value == prior['files'][name]
    assert b'FAILED (failures=2)' in log('before-py') and b'fail 2' in log('before-js')
    for label, count in [('recovery', 42), ('py', 101), ('bridge', 16), ('receipts', 23)]:
        raw = log(label)
        assert f'Ran {count} tests'.encode() in raw and raw.strip().endswith(b'OK')
    assert all(x in log('node-7.47.0') for x in (b'# pass 110', b'# fail 0', b'# skipped 0'))
    old, current = (read(HERE / name) for name in ('before.json', 'after.json'))
    names = [t['case'] for t in scenarios()]
    assert len(names) == len(set(names)) == 78
    assert names == old['cases'] == current['cases'] and old['native'] == current['native']
    for name, field in zip(names, current['native'], strict=True):
        kind, label = name.split('-', 1)
        label = label.rsplit('-', 1)[0]
        valid = (label in ('primary', 'fallback', 'limit', 'id-limit', 'id-emoji') or
                 (kind == 'function' and label in ('unicode', 'period')))
        if valid:
            assert field == 'ok', name
        elif label.startswith('id-'):
            assert field == 'messages[0].tool_calls[0].id'
        elif kind == 'legacy':
            assert field == 'messages[0].function_call.name'
        else:
            assert field == f'messages[0].tool_calls[0].{kind}.name'
    expected = [x == 'ok' for x in current['native']]
    assert Counter(expected) == {True: 20, False: 58}
    for key in ('python', 'node-6.34.0', 'node-7.47.0'):
        assert all(type(v) is bool for v in old[key] + current[key])
        assert old[key] == [True] * len(names)
        assert current[key] == expected
    print('Chat tool identity verified across JSON, SSE and both historical records.')


if __name__ == '__main__':
    verify()
