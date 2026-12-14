"""Check the registered clients, real project results and offline program replay."""
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from programs import matrix, originals, read, transport

ROOT = HERE.parents[2]
RELEASE = HERE.parent / 'serve-inference-contract-release-20261214'
PREVIOUS = HERE.parent / 'serve-response-tool-discovery-20261214'


def load(name):
    return json.loads((HERE / name).read_bytes())


def verify_baseline():
    baseline = load('baseline.json')
    packages = load(RELEASE / 'registration/packages.json')
    issued = load(RELEASE / 'issued.json')['publication']
    prior = load(PREVIOUS / 'change-validation.json')['inputs']
    assert issued['publication_revision'] == baseline['revision'] == 782
    assert set(baseline['installed']) == set(packages) == {'primary', 'fallback'}
    assert baseline['installed'] == load(PREVIOUS / 'baseline.json')['installed']
    for role, package in packages.items():
        assert baseline['packages'][role] == issued[role] == package['manifest_sha256']
        for ext in ('py', 'mjs'):
            name = 'tools/serve_responses/stream_client.' + ext
            digest = baseline['installed'][role][name]
            assert digest == package['client_files'][name]
            assert baseline['files'][name] == prior[name] != digest
            assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() not in (prior[name], digest)


def verify_native():
    real = originals()
    assert len(real) == 9 and len({r['resource']['id'] for r in real.values()}) == 7
    assert sum(len(r['events']) for r in real.values()) == 57
    for kind in ('function', 'custom'):
        first = real[kind]['resource']
        program, child = first['output']
        request = real[kind + '-answer']['request']
        answer = real[kind + '-answer']['resource']
        stored = real[kind + '-get']['resource']
        assert request['tool_choice'] == 'none' and stored['id'] == answer['id']
        assert program['call_id'] == child['caller']['caller_id'] == answer['output'][0]['call_id']
        assert request['input'][0]['call_id'] == child['call_id']
        assert request['input'][0]['type'] == child['type'] + '_output'
        assert answer['output'][0] == stored['output'][0]
        assert 'docs/MODEL.md' in answer['output'][0]['result']
        if kind == 'function':
            assert request['previous_response_id'] == first['id']
        else:
            assert request['conversation'] == real[kind]['request']['conversation']
        # GET omits unrequested logprobs. Displayed text and program results must agree.
        shown = answer['output'][1]['content'][0]
        retrieved = stored['output'][1]['content'][0]
        assert shown['text'] and shown['text'] == retrieved['text']
        assert shown['logprobs'] == [] and retrieved.get('logprobs') is None
    return real


def main():
    verify_baseline()
    real = verify_native()
    rows = matrix()
    expected = {k: v['valid'] for k, v in rows.items()}
    assert len(rows) == 78 and sum(expected.values()) == 18 and all(expected[k] for k in real)
    assert load('before.json') == load('installed.json') == dict.fromkeys(rows, True)
    for key, fields in (('custom', ('code', 'fingerprint')), ('custom-answer', ('status', 'result'))):
        for mode in ('stream', 'lookup', 'suffix'):
            suffix = '-' + key + '-' + mode
            assert expected['kept' + suffix]
            for field in ('id', 'call_id', *fields):
                assert not expected[field + suffix]
                bad, good = rows[field + suffix], rows['kept' + suffix]
                assert bad['resource'] == good['resource'] and bad['events'] != good['events']
    assert rows['kept-custom-answer-lookup']['resource'] == real['custom-get']['resource']
    assert all(expected[k] for k in ('incomplete', 'resume-function', 'resume-custom'))
    assert not any(expected[k] for k in ('orphan', 'wrong-parent', 'disabled', 'reverse', 'duplicate-item',
                                         'no-authorization', 'no-selection', 'reused-as-child', 'unknown-status'))
    assert read(ROOT / 'tools/serve_responses', 'after') == load('after.json') == expected
    assert {k: v['valid'] for k, v in transport().items()} == expected
    sdk = load('sdk.json')
    assert set(sdk) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                        'node-6.34.0', 'node-7.47.0'}
    assert all(verdicts == expected for verdicts in sdk.values())
    checks = load('checks.json')
    assert 'Ran 51 tests' in ''.join(checks['python-final.log']) and checks['python-final.log'][-1] == 'OK\n'
    node = ''.join(checks['node-final.log'])
    assert 'pass 48\n' in node and 'fail 0\n' in node
    print('9 native records, 57 stream cut points, 18 accepted and 60 rejected by all readers. '
          'Six recorded SDK results agree.')


if __name__ == '__main__':
    main()
