"""Verify the scoped native decisions, both publications and the retained failures."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import edge
import names
import rows
import selection


def read(name):
    value = (HERE / name).read_bytes()
    return json.loads(gzip.decompress(value) if name.endswith('.gz') else value)


def digest(text):
    return sha256(text.encode()).hexdigest()


def verify_build(data):
    drivers = read('drivers.json.gz')
    for name, source in drivers.items():
        if name.endswith('.py'):
            compile(source, name, 'exec')
    old = drivers['response.cpp']
    new = (HERE / 'recheck.cpp').read_text()
    assert 'MaybeRunToolResultWorker' not in old and 'MaybeRunToolResultWorker' in new
    linked = read('../serve-nested-chat-fields-20261217/audio-build.json')
    engine = read('../serve-dense-json-admission-20261217/native.json')
    for mode, source, log in [('response', old, 'compile.log'), ('recheck', new, 'rebuild.log')]:
        probe = read(mode + '-build.json')
        assert probe['test_sources'] == {mode + '.cpp': digest(source)}
        assert probe['inputs'] == engine['sources'] == 1156
        assert probe['source_manifest'] == engine['source_manifest'] == linked['source_manifest']
        assert probe['linked'] == linked['linked'] and len(probe['linked']) == 14
        assert probe['linked']['libq4t_server.a'] == engine['server']
        assert data['logs'][log].split() == [mode, probe['sha256'], '14']
    failed = {k for k, r in data['native'].items() if r['native']['status'] == 503}
    assert len(failed) == 4 and data['recheck'].keys() == failed
    for k in failed:
        entry = data['native'][k]
        assert k.endswith('scope-different-result')
        assert entry['native']['code'] == 'tool_result_validation_unavailable'
        assert not entry['native']['accepted'] and data['recheck'][k]['native']['accepted']
        assert entry['sha'] == data['recheck'][k]['sha']
    assert 'AssertionError' in data['logs']['native.log']
    assert 'SyntaxError' in data['logs']['retry.log']


def expected(key):
    op, label = key.split('-', 1)
    if label.startswith(('plain-', 'agent-')):
        group, case = label.split('-', 2)[1:]
        if group in ('json', 'function'):
            return case in """ok empty equal enum-null recursive ref-escape ref-percent
                ref-empty-token ref-array depth10 ref-and-any coercion""".split()
        assert group == 'scope'
        if case in ('text-null', 'tools-null'):
            return op == 'count'
        return case in """format-optional format-false format-null format-text format-json-object
            empty null inferred infer-null loose loose-open different-result mixed
            namespace-ok namespace-null custom""".split()
    return label in """format-max fn-empty ns-empty fn-open ns-open fn-null ns-null ns-utf8
        fn-null-desc ns-null-desc ns-custom name-disabled name-advisory name-unknown name-prefixed
        name-reserved name-max name-ns-max name-ns-utf8 name-deferred name-deferred-off caller-direct
        distinct-ns limit selector-bare selector-dot selector-global selector-kind selector-disjoint
        selector-distinct selector-repeat-across-types selector-absent-auto selector-unicode
        selector-prefix""".split()


def verify_rows(data):
    receipt = data['receipt']['data']
    assert data['after'] == data['final']
    assert data['native'].keys() == data['before'].keys() == data['final'].keys()
    assert data['previous'].keys() == data['controls'].keys()
    assert len(data['native']) == 428 and len(data['controls']) == 148
    seen, unique, total = set(), {}, Counter()
    checks = markers = 0
    for mod, bucket in [(rows, 'native'), (edge, 'edge'), (names, 'names'), (selection, 'selection')]:
        samples = dict(mod.rows())
        assert samples.keys() == data[bucket].keys() and not seen.intersection(samples)
        seen.update(samples)
        for k, record in samples.items():
            valid = expected(k)
            raw = data['recheck'].get(k, data[bucket][k])
            assert raw['sha'] == digest(rows.encode(record))
            result = raw['native']
            assert result['accepted'] is valid and result['status'] == (200 if valid else 400)
            if not valid:
                assert result['param'] and result['code'] in (
                    'invalid_request', 'invalid_output_constraint', 'invalid_mcp_binding')
            if bucket == 'native':
                a, b = data['before'][k], data['final'][k]
                assert a.keys() == b.keys() == {'application', 'openapi-all', 'openapi-selector',
                                                 'bundle-all', 'bundle-selector'}
                before, after = list(a.values()), list(b.values())
            else:
                before, after = data['previous'][k], data['controls'][k]
                assert len(after) == 2
            assert len(before) == len(after) and len(set(before)) == 1
            assert all(v is valid for v in after)
            checks += len(after)
            tag = (valid, before[0])
            total[tag] += 1
            assert unique.setdefault(json.dumps(record, sort_keys=True), tag) == tag
            lookup = dict(record['body'], q4t_replay_only=True)
            assert receipt[k]['sha'] == digest(rows.encode(lookup))
            verdict = receipt[k]['verdict']
            assert verdict == (dict(count=False) if record['count'] else dict(creation=valid, bundle=valid))
            markers += len(verdict)
    assert receipt.keys() == seen and (len(seen), len(unique), checks, markers) == (576, 574, 2436, 864)
    assert total == {(True, True): 190, (True, False): 42, (False, True): 294, (False, False): 50}
    assert Counter(unique.values()) == total - Counter({(True, True): 2})


def verify_projection(data):
    diff = data['receipt']['diff']
    doc = read('../../serve-application-v1.schema.json')['$defs']
    allowed = set()
    for key in ('response_create', 'input_tokens_request'):
        allowed.update([doc[key]['$ref'].split('/')[-1], 'agent_history_' + key])
    assert set(diff['changed']) == allowed
    assert set(diff['new']) == {'response_' + k for k in ('function_arguments', 'generation_format',
        'request_tools', 'request_function', 'request_custom', 'request_namespace')} | {'schemaNode'}
    unchanged = sorted(doc.keys() - set(diff['new']) - allowed)
    assert len(unchanged) == diff['unchanged'] == 4867
    assert digest(rows.encode({k: doc[k] for k in unchanged})) == diff['sha']
    logs = data['logs']
    initial, final = data['suites']['exits'], data['finish']['exits']
    failed = 'test_generation_schema.py'
    assert len(initial) == 9 and {k for k,v in initial.items() if v} == {failed}
    assert 'FAILED (failures=1)' in logs['suite-' + failed + '.log']
    assert "endpoint='input_tokens'" in logs['suite-' + failed + '.log']
    assert final == dict(corrected=0, adjacent=0, application=0, final=0)
    tests = [logs['suite-' + key + '.log'] for key in initial if 'test_' in key and key != failed]
    tests.extend([logs['corrected.log'], logs['adjacent.log']])
    assert all(t.rstrip().endswith('OK') for t in tests)
    assert sum(int(re.search(r'Ran (\d+) tests', s)[1]) for s in tests) == 109


if __name__ == '__main__':
    records = read('observations.json.gz')
    verify_build(records)
    verify_rows(records)
    verify_projection(records)
    print('PASS: 576 cases, 574 unique, 2436 schema checks, 864 lookup checks, 109 tests')
