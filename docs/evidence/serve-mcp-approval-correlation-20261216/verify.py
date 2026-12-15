"""Check the package, typed calls, interruption controls and each SDK decision offline."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2])]
from scenarios import ROOT, WIRE, rows
from tools.serve_responses.stream_client import ResponseStreamProtocolError, read_response_resource


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def result(name):
    return gzip.decompress((HERE/(name+'.gz')).read_bytes())


def read(path):
    return json.loads(path.read_bytes())


def check_inputs():
    old = read(HERE.parent/'serve-tool-item-metadata-20261216/readback.json')
    new = read(HERE/'readback.json')
    assert old['final_archive_sha256'] == new['previous_archive_sha256']
    assert len({new[key+'_archive_sha256'] for key in ('previous', 'final')} |
               {new['interrupted_candidate_sha256']}) == 3
    assert new['live_tool_requests'] == new['model_starts'] == 0 and new['recorded_wire_sha256'] == digest(WIRE)
    assert new['files'].keys() == old['files'].keys() and len(new['files']) == 8
    readers = {'tools/serve_responses/stream_client.'+ext for ext in ('py', 'mjs', 'd.mts')}
    for key, value in new['files'].items():
        assert value == digest(ROOT/key) and (key in readers) == (old['files'][key] != value)
    installed = read(HERE.parent/'serve-responses-group-20261215/registration/packages.json')
    assert installed.keys() == new['packages'].keys() == {'primary', 'fallback'}
    for role, observed in new['packages'].items():
        assert observed['manifest_sha256'] == installed[role]['manifest_sha256']
        assert observed['client_files'].keys() == readers
        for name, value in observed['client_files'].items():
            assert installed[role]['client_files'][name] == value != new['files'][name]
    assert b'FAILED (failures=11, errors=2)' in result('before-py.log') and b'fail 5' in result('before-js.log')
    for lang in ('py', 'js'):
        assert b'MCP approval conflicts with request' in result('edge-'+lang+'.log')
    assert b'Ran 133 tests' in result('after-py.log') and result('after-py.log').strip().endswith(b'OK')
    assert all(v in result('after-js.log') for v in (b'pass 126', b'fail 0', b'skipped 0'))
    assert (HERE/'ts.log').read_text().splitlines() == [
        'node-'+v+' Version 5.9.3 '+digest(HERE/'options.mts') for v in ('6.34.0', '7.47.0')]


def verify():
    check_inputs()
    cases = rows()
    before, after = (json.loads(result(k+'.json')) for k in ('before', 'after'))
    assert before.keys() == after.keys() == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                                             'node-6.34.0', 'node-7.47.0'}
    assert len(cases) == 79
    totals = Counter()
    for key, case in cases.items():
        mode, valid, rid = case['mode'], case['valid'], case['id']
        prior = read_response_resource(json.loads(case['prior']), request=case['initial'])
        proposals = None if case['inline'] else [prior['output'][-1]]
        try:
            read_response_resource(json.loads(case['saved']), response_id=rid, request=case['request'],
                                   mcp_approval_requests=proposals)
        except ResponseStreamProtocolError as exc:
            assert not valid and exc.response_id == rid, key
        else:
            assert valid, key

        def expected(accepted):
            methods = ['prior', 'GET' if mode == 'json' else 'POST']
            if mode == 'lookup' or (mode == 'prefix' and accepted):
                methods.append('GET')
            position = {'json': None, 'prefix': 0, 'lookup': 0, 'sse': 12 if accepted else 0,
                        'suffix': 12 if accepted else 5}[mode]
            return ['completed' if accepted else 'rejected', rid, methods, position]

        for version in before:
            paths = {'node'} if version.startswith('node-') else {'sync', 'asynchronous'}
            assert before[version].keys() == after[version].keys() == cases.keys()
            assert before[version][key].keys() == after[version][key].keys() == paths
            for path in paths:
                originally = key != 'approved/json/in_progress'
                assert before[version][key][path] == expected(originally), (version, key, path)
                assert after[version][key][path] == expected(valid), (version, key, path)
                totals['retained' if valid else 'rejected'] += 1
                totals['previously_accepted_invalid'] += int(not valid and originally)
                totals['bad_prefix_no_lookup'] += int(not valid and mode == 'prefix')
    assert totals == dict(retained=240, rejected=550, previously_accepted_invalid=540, bad_prefix_no_lookup=80)
    print(dict(totals))


if __name__ == '__main__':
    verify()
