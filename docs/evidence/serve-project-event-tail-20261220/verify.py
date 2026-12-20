"""Check the recorded regressions, SDK cross-product and process boundaries."""
import gzip
from itertools import product
import json
from pathlib import Path
import re

root = Path(__file__).parent


def load(name):
    return json.loads((root/(name+'.json')).read_bytes())


old, new = load('before'), load('after')
assert len(old) == len(new) == 4
for i, endpoint in enumerate(('chat', 'responses')):
    whole, cut = 2*i, 2*i+1
    assert old[whole] == new[whole]
    assert new[whole]['outcome'] == ('ProtocolError', 'ResponseStreamProtocolError')[i]
    assert not new[whole]['final'] and new[whole]['reads'] == i
    for rows in (old, new):
        assert rows[whole]['transport'] == rows[cut]['transport'] == endpoint
        assert not rows[whole]['cut'] and rows[cut]['cut']
        full, short = rows[cut]['frames_size']
        assert full > short > 32 and rows[whole]['frames_size'] == [full, full]
    assert old[cut]['frames_size'] == new[cut]['frames_size']
    assert old[cut]['outcome'] == 'ok 792' and old[cut]['reads'] == 1 and old[cut]['final']
    assert new[cut]['outcome'] == 'UnresolvedRead' and not new[cut]['final']
    assert new[cut]['reads'] == i and new[cut]['calls'] == old[cut]['calls'][:i+1]

record = load('reopen')
assert record['previous_sha256'] == 'e097d8ddbf4d949a4e7703dbd3ac6aef6156e6fc856b2ef851ced08f42868bc1'
flags = (False, True)
versions = [f'{name}-release-v{v}' for name in ('chat', 'responses') for v in (3, 4)]
assert len(record['runs']) == 8
assert {(r['version'], r['structured']) for r in record['runs']} == set(product(versions, flags))
for run in record['runs']:
    chat = run['version'].startswith('chat')
    legacy = run['version'].endswith('v3')
    steps = run['steps']
    actions = [s['action'] for s in steps]
    assert actions == (['old-start', 'resume', 'old-offline'] if legacy else
                       ['start', 'old-reject', 'resume', 'old-reject', 'offline'])
    assert steps[0]['outcome'] == 'cut'
    assert steps[-1]['outcome'] == steps[actions.index('resume')]['outcome']
    assert re.fullmatch('[a-f0-9]{64}', steps[-1]['outcome'])
    assert sum(s['reads'] for s in steps) == 1
    assert [req for s in steps for req in s['calls']] == (
        ['tool-first', 'tool-lookup', 'answer-first'] if chat else ['call-create', 'answer-create', 'answer-get'])
    for s in steps:
        if s['action'] == 'old-reject':
            assert s['outcome'] == 'rejected' and not s['calls'] and not s['reads']
    assert not steps[-1]['calls'] and not steps[-1]['reads']

logs = json.loads(gzip.decompress((root/'contracts.json.gz').read_bytes()))
for file, count in [('py.log', 95), ('downgrade.log', 2)]:
    assert f'Ran {count} tests in ' in logs[file] and logs[file].endswith('OK\n')
assert 'test_v4_tail_write_interruptions_and_cross_operation_swap' in logs['py.log']
for version in ('2.8.1', '2.33.0', '3.42.1', '3.55.1'):
    chat = logs['python-'+version+'.log']
    assert 'Ran 8 tests in ' in chat and chat.endswith('OK\n')
    assert 'test_cancel_conflicting_replay_lost_answer_and_offline_proof' in chat
    sdk = logs['python-'+version+'.json']
    assert sdk['version'] == version and len(sdk['cases']) == 8
    assert {(r['asynchronous'], r['beta'], r['structured']) for r in sdk['cases']} == set(product(flags, repeat=3))
    for row in sdk['cases']:
        assert row['requests'] == ['POST', 'POST', 'GET'] and row['reads'] == 1
        assert len(set(row['cuts'])) == 5 and row['cuts'][0] == 32
        assert row['refused'] == 10 and row['reopened'] == 792
for file in ('js.log', 'node-6.34.0.tap', 'node-7.47.0.tap'):
    log = logs[file]
    assert 'pass 21\n' in log and 'fail 0\n' in log and 'skipped 0\n' in log
    assert log.count('cut at an answer event boundary') == 2
    assert 'Chat detects a missing tool event before sending or reading' in log
print('Verified two original failures, eight process handoffs, six SDK versions and 320 Responses refusals')
