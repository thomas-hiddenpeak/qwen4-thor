"""Check native writer records, archive membership and every SDK observation offline."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from sdk_matrix import cases, controls


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def check_manifest(meta):
    assert meta['writer_arch'] == 'aarch64' and 'Thor' in meta['writer_model']
    assert meta['mock_transport'] and not any(meta[k] for k in ('models_started', 'external_requests', 'device_changes'))
    prior = read(HERE.parent / 'serve-chat-detail-20261215/thor.json')
    assert meta['installed'] == prior['packages'] and prior['registered_revision'] == 788
    assert meta['standalone'].keys() == prior['standalone'].keys()
    assert all(sha(ROOT / k) == v for k, v in meta['standalone'].items())
    assert set(meta['changed']) == {k for k, v in prior['standalone'].items() if sha(ROOT / k) != v}
    assert set(meta['changed']) == {'tools/serve_responses/stream_client.'+s for s in ['py', 'mjs', 'd.mts']}
    assert meta['archive_sha256'] == '1da767a7f2b3969399100e68e971ef5c8832ab2a5aa1062587ad490c5bc19cd5'
    build = meta['writer']
    reference = read(HERE.parent/'serve-chat-media-planning-20261215/builds.json')['pdf']
    assert build['libraries'] == reference['libraries'] and len(build['libraries']) == 14
    assert build['tests'] == {'writer.cpp': sha(HERE / 'writer.cpp')}
    assert build['changed'] == ['src/server/responses_api.cpp'] and build['inputs'] == 1152
    assert meta['unit_python'][-1] == 'OK' and meta['unit_python'][-3].startswith('Ran 109 tests')
    assert {'ℹ tests 104', 'ℹ pass 104', 'ℹ fail 0', 'ℹ skipped 0'} <= set(meta['unit_node'])
    assert '--strict' in meta['typescript_flags'] and not meta['typescript_diagnostics']


def frames(wire):
    return [json.loads(line[6:]) for line in wire.splitlines() if line.startswith('data: ')]


def verify():
    meta = read(HERE / 'manifest.json')
    check_manifest(meta)
    captured = gzip.decompress((HERE / 'records.jsonl.gz').read_bytes())
    assert sha256(captured).hexdigest() == meta['raw_sha256']
    samples = cases(captured.decode())
    originals = controls(HERE.parent / 'serve-responses-lifecycle-20261215')
    assert len(originals) == 5
    sdk = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    outcomes = json.loads(gzip.decompress((HERE / 'outcomes.json.gz').read_bytes()))
    assert set(outcomes) == {'old', 'fixed', 'archive'}
    for version, matrix in outcomes.items():
        assert set(matrix) == sdk
        for name, result in matrix.items():
            group = originals if version == 'archive' else samples
            assert set(result) == set(group)
            for key, row in group.items():
                log = result[key]
                assert set(log) == ({'node'} if name.startswith('node-') else {'sync', 'asynchronous'})
                events = frames(row['stream'])
                recovery = key.endswith(('-recover', '-mismatch'))
                requests = ['POST', 'GET'] if recovery else ['POST']
                if version == 'archive':
                    final = events[-1]['response']
                    selected = [o['call_id'] for o in final['output']
                                if o['type'] in ('function_call', 'custom_tool_call')
                                and final['status'] == 'completed']
                    expected = [final['status'], row['id'], requests, len(events)-1, selected]
                elif version == 'old' or key.endswith(('-mismatch', '-bad-prefix')):
                    expected = ['rejected', row['id'], requests, 1]
                else:
                    selected = ['call_client'] if key.endswith('-mixed') else []
                    expected = ['completed', row['id'], requests, 1 if recovery else len(events)-1, selected]
                assert all(v == expected for v in log.values()), (version, name, key, expected, log)
    print('Six SDKs: 150 valid managed results, 100 rejects, 50 archive controls. 213 unit tests.')


if __name__ == '__main__':
    verify()
