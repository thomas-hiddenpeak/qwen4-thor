"""Verify the targeted CPU and in-memory transport evidence from the repository root."""
import gzip
import hashlib
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
NATIVE = HERE.parent/'serve-compact-retained-20261220'
PREV = HERE.parent/'serve-node-compact-history-20261220'
TOOLS = HERE.parent/'serve-node-compact-tools-20261220'
cases = runpy.run_path(str(HERE/'cases.py'))['cases']
prior = runpy.run_path(str(TOOLS/'verify.py'))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def unpack(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def host_tests():
    data = unpack(HERE/'host.json.gz')
    link = data['units_link']
    identity = json.loads((NATIVE/'parent-native.json').read_bytes())
    manifest = gzip.decompress((NATIVE/'parent-sources.json.gz').read_bytes())
    assert sha(manifest) == identity['source_manifest'] == link['manifest']
    assert len(json.loads(manifest)) == identity['sources'] == 1157
    for name, pin in json.loads(manifest).items():
        assert sha((ROOT/name).read_bytes()) == pin, name
    assert link['engine'] == identity['engine']
    assert link['linked'] == unpack(NATIVE/'parent-host.json.gz')['units_link']['linked']
    assert data['build'] == 'units '+link['binary']+'\n'
    assert 'ObjectWorkerEntryForTesting' in data['first']
    assert '-Werror' in data['drivers']['test-link.py']
    assert set(link['inputs']) == {'entry.cpp', 'selector.cpp', 'tests/server_responses_async_test.cpp'}
    for name, pin in link['inputs'].items():
        raw = (ROOT/name).read_bytes() if '/' in name else data['drivers'][name].encode()
        assert sha(raw) == pin
    api = (ROOT/'tests/server_responses_api_test.cpp').read_text()
    selector = data['drivers']['selector.cpp']
    assert selector[selector.index('Q4T_TEST'):].strip() in api
    assert selector[selector.index('bool Ok'):selector.index('}  // namespace')].strip() in api
    tests = [line[7:] for line in data['run'].splitlines() if line.startswith('[PASS] ')]
    assert len(set(tests)) == 5 and data['run'].endswith('5 tests, 5 passed, 0 failed, 0 skipped\n')
    assert 'responses_compact_file_count_and_second_window_match_generation' in tests
    required = (ROOT/'tools/release/required_host_tests.txt').read_text().splitlines()
    for name in tests:
        assert name in required and '"'+name+'"' in data['drivers']['entry.cpp']
    assert 'test_compact_custom_history_matches_all_replay_inputs' in data['schema']
    assert 'Ran 2 tests' in data['schema'] and data['schema'].endswith('OK\n')


def check_run(tag, run, old, baseline, bundle):
    assert run['modules'] == {Path(key).name: bundle['files'][key] for key in bundle['changed']}
    assert 'inspectCompactArchive(response)' in run['compiled']['archive.mjs']
    assert 'readCompactWindow(pending)' in run['compiled']['client.mjs']
    assert run['lookup'] == {tag: baseline['lookups'][tag]['new']}
    assert run['web'] == baseline['windows'][tag]['new']['results']
    assert len(run['lookup'][tag]) == 47 and len(run['web']) == 165
    standard = json.dumps(old, ensure_ascii=False, separators=(',', ':'))+'\n'
    assert sha(standard.encode()) == baseline['replays'][tag]['examples']
    expected = prior['windows'](tag)
    assert expected == old['results']
    assert run['results']['negative'] == old['negative'] == prior['faults']()
    archive = {}
    digest = prior['digest']
    for row in cases(tag):
        key, window = row['key'], row['window']
        legacy = row.get('archive', False)
        if not (legacy or key.endswith('-public') or '/native-' in key):
            continue
        path = '/v1/responses/compact'+('?beta=true' if row['query'] else '')
        first = [path, digest(row['request'])]
        states = [i.get('status') for i in window['output'] if i['type'].startswith('custom_tool_call')]
        if legacy:
            assert states == ['completed', 'completed'] and expected[key]['status'] == 'sent'
            expected[key] = dict(sent=[first], status='rejected')
        elif key.endswith('-public'):
            assert states == [None, None] and key not in expected
            body = dict(model=row['request']['model'], input=window['output'], store=False)
            expected[key] = dict(sent=[first, ['/v1/responses', digest(body)]],
                                 status='sent', window=digest(window))
        else:
            assert row['reply']['output'][-1]['content'][0]['text'] == '794'
            assert states and not any(states)
        archive[key] = dict(states=states, sent=['https://q4t.invalid'+path] if legacy else [])
    assert len(archive) == 17 and run['archive'] == archive
    assert run['results']['results'] == expected and len(expected) == 229
    assert sum(o['status'] == 'sent' for o in expected.values()) == 51


def main():
    assert __debug__
    host_tests()
    bundle = json.loads((HERE/'readback.json').read_bytes())
    before = json.loads((PREV/'readback.json').read_bytes())
    assert bundle['previous_archive_sha256'] == before['final_archive_sha256']
    assert bundle['files'].keys() == before['files'].keys() and len(bundle['files']) == 8
    assert sorted(k for k, pin in bundle['files'].items() if before['files'][k] != pin) == bundle['changed']
    assert bundle['changed'] == ['tools/serve_responses/stream_client.'+ext for ext in ('d.mts','mjs')]
    for key, pin in bundle['files'].items():
        assert sha((ROOT/key).read_bytes()) == pin, key
    baseline = unpack(PREV/'observations.json.gz')
    data = unpack(HERE/'observations.json.gz')
    assert '# pass 8\n# fail 0' in data['tests']
    assert data['node'] == 'v24.18.0' and data['compiler'] == 'Version 5.9.3'
    assert set(data['runs']) == {'node-6.34.0', 'node-7.47.0'}
    for tag, run in data['runs'].items():
        check_run(tag, run, unpack(TOOLS/'observations.json.gz')['runs'][tag]['examples'], baseline, bundle)
    print('5 host, 2 schema, 8 Node tests. 102 continuations, 356 stops, 34 archive reads, 72 faults.')


if __name__ == '__main__':
    main()
