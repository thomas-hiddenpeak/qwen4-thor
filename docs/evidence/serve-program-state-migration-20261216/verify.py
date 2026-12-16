"""Read only the pinned host, library, and permit observations."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
import cases
import pending

ISSUED = HERE.parent / 'serve-storage-guard-release-20261216'
INLINE = HERE.parent / 'serve-program-inline-files-20261216'


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def verify_permits(rows):
    old, new = rows['before.json'], rows['after.json']
    assert len(old) == len(new) == len({row['case'] for row in new}) == 68
    assert sum(row['allowed'] and not row['expected'] for row in old) == 34
    assert sum(row['allowed'] and not row['expected'] and row['automatic'] for row in old) == 11
    assert sum(row['allowed'] for row in new) == 3
    for a, b, (name, _, _, auto, expected) in zip(old, new, cases.cases(), strict=True):
        assert a['case'] == b['case'] == name
        assert a['automatic'] is b['automatic'] is auto
        assert a['expected'] is b['expected'] is expected
        assert b['allowed'] is expected and b['reason']
        if expected:
            assert a == b and b['reason'].endswith('v1' if auto else 'v3')
    for filename, count in [('unit.log', 78), ('register.log', 23)]:
        output = rows[filename]
        assert re.search(rf'Ran {count} tests in [0-9.]+s\n\nOK\n\Z', output)
        assert output.count(' ... ok\n') == count
    assert 'test_program_file_upgrade_keeps_v1' in rows['unit.log']
    assert 'test_recovery_rejects_json_type_changes' in rows['unit.log']


def verify_device():
    host = read(HERE/'host.json')
    assert host['model'].find('Thor') >= 0 and host['arch'] == 'aarch64'
    assert host['source'] == sha(ROOT/'tools/serve_recovery/profile_migration.py')
    assert host['observed_unchanged'] is True and host['model_starts'] == 0 and host['revision'] == 792
    packages = read(ISSUED/'registration/packages.json')
    grants = {}
    for role in ('primary', 'fallback'):
        grant = read(ISSUED/f'migration-{role}.json')
        receipt = host['profiles'][role]
        assert receipt['manifest'] == grant['target'] == packages[role]['manifest_sha256']
        assert receipt['profiles'] == packages[role]['profile_sha256']
        grants[role] = grant['automatic_peer_sha256']
    for source, peer in [('primary', 'fallback'), ('fallback', 'primary')]:
        a, b = host['journals'][source]
        assert a['grant'] == grants[source] and b['grant'] == grants[peer]
        assert a['registry'] == host['journals'][peer][1]['registry'] != b['registry']
        assert a['history'] == b['history'] and a['intent'] == b['intent']
        for revision, row in enumerate((a, b), 2):
            assert row['target'] == 'light' and row['revision'] == revision and row['entries'] == 1
            assert row['ordinary_writer_blocked'] is True and row['receipt_replayed'] is True
            assert row['logical_ns'] == 10**9 and row['not_before_ns'] == 301 * 10**9


def verify_native(rows):
    native = read(INLINE/'native.json')
    assert cases.CURRENT['new_program_state_version'] == 2
    assert cases.CURRENT['program_state_versions'] == [1, 2]
    assert 'tool_result_validation_unavailable' in rows['replay-01.log']
    for name in ('issued', 'candidate'):
        binary = rows[name+'-build.json']
        assert binary['previous'] == native['prior'] and binary['inputs'] == native['sources']
        assert binary['test_sources']['pending.cpp'] == sha(HERE/'pending.cpp')
        assert binary['changed'] == {k:v[1] for k,v in native['changed'].items()}
        libs = read(ISSUED/'primary-linked.json')['libraries']
        if name == 'candidate':
            libs['libq4t_server.a'] = native['server']
            assert binary['source_manifest'] == native['source_manifest']
            assert binary['test_sources']['server_responses_program_test.cpp'] == sha(
                ROOT/'tests/server_responses_program_test.cpp')
        else:
            assert binary['source_manifest'] == read(ISSUED/'primary-incremental.json')['source_manifest']
        assert libs == binary['linked'] == rows[name+'-first.json']['linked']
        assert rows['build-02-'+name+'.log'].split() == [name, binary['sha256'], str(len(libs))]
    files = {}
    for row, (binary, label, mode) in zip(rows['replay-02.jsonl'], pending.STEPS, strict=True):
        assert (row['binary'], row['label'], row['mode']) == (binary, label, mode)
        assert row['status'] == 0 and row['observation'] == pending.EXPECTED[mode]
        assert row['previous'] == files.get(label)
        assert re.fullmatch('[0-9a-f]{64}', row['result'])
        if mode == 'start':
            files[label] = row['result']
        elif mode in ('v1', 'v2'):
            files[label+'.done'] = row['result']
        else:
            assert row['result'] == files[label]
    assert len(set(files.values())) == 4


if __name__ == '__main__':
    observations = json.loads(gzip.decompress((HERE/'observations.json.gz').read_bytes()))
    verify_permits(observations)
    verify_device()
    verify_native(observations)
    print('PASS 68 decisions, 101 tests, four journal transitions and nine VM invocations')
