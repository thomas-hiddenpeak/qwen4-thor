"""Verify the retained results without a model, SDK installation or external repo."""
from hashlib import sha256
from itertools import product
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
assert __debug__


def load(name):
    return json.loads((HERE / name).read_bytes())


def digest(path):
    return sha256((ROOT / path).read_bytes()).hexdigest()


def probes(name):
    rows = (HERE / name).read_text().splitlines()
    result = {tuple(line.split()[:2]): line for line in rows}
    assert len(rows) == len(result) == 6
    assert set(result) == set(product(('call', 'answer'), ('stable', 'timestamp', 'regress')))
    return result


before, after = probes('probe.log'), probes('probe-fixed.log')
assert 'delivered rev792 reads 1' in before['call', 'timestamp']
for turn in ('call', 'answer'):
    assert 'ResponsePending Stored response is queued' in before[turn, 'regress']
    assert after[turn, 'stable'] == before[turn, 'stable']
    assert 'delivered rev792 reads 1' in after[turn, 'stable']
    for variant, message in [('timestamp', 'Replay changed response identity'),
                             ('regress', 'Pending response returned to queue')]:
        line = after[turn, variant]
        assert 'ResponseStreamProtocolError ' + message in line
        if turn == 'call':
            assert line.endswith("reads 0 requests ['call-create', 'call-get']")
        else:
            assert line.endswith("reads 1 requests ['call-create', 'answer-create', 'answer-get', 'answer-get']")

packages = load('packages.json')
assert packages['changed'] == ['tools/examples/response_project_receipt.py']
assert len(packages['files']) == 14
for path, expected in packages['files'].items():
    # The tools repository extracts two modules from the engine task store.
    if not path.startswith('tools/project_tasks/'):
        assert digest(path) == expected
archives = packages['archives']
assert {k: v['files'] for k, v in archives.items()} == dict(lookup=14, reader=8, followup=10, title=16)
for name, item in archives.items():
    assert (item['sha256'] != item['previous']) == (name == 'lookup')
assert archives['lookup']['sha256'] == '2f47a14b398c4dc2b7d99d71ee581af9f164947cc5834c8243a99ed20bb047a5'

host = load('host.json')
assert load('isolated-host.json') == host
assert host['arch'] == 'aarch64' and 'Thor' in host['model']
assert len(host['cuts']) == 4
assert {(c['turn'], c['boundary']) for c in host['cuts']} == set(
    product(('call', 'answer'), ('_append', '_publish')))
for cut in host['cuts']:
    assert cut['exit'] == 77 and cut['revision'] == 798
    assert all(cut[key] is True for key in ('protected_read', 'offline_unchanged', 'poll_recovered'))
    conflicts = ['unexpected_tip']
    if cut['turn'] == 'answer':
        conflicts += ['missing_history', 'different_stream_time']
    assert cut['conflicts_stopped_without_changes_or_sends'] == conflicts
    expected = (['call-get', 'call-get', 'answer-create'] if cut['turn'] == 'call'
                else ['call-create', 'answer-create', 'answer-get', 'answer-get'])
    assert cut['observed_requests'] == expected
assert host['versions'] == [
    dict(writer=f'responses-release-v{version}', original_files_preserved=True,
         revision=798, older_reader_stopped=version == 7,
         observed_requests=['call-create', 'call-get', 'answer-create']) for version in (6, 7)]

versions = {'2.8.1': '6.34.0', '3.42.1': '6.34.0', '2.33.0': '7.47.0', '3.55.1': '7.47.0'}
rows = load('sdk.json')
axes = ('version', 'sync', 'beta', 'structured')
index = {tuple(row[k] for k in axes): row for row in rows}
assert len(index) == len(rows) == 32
assert set(index) == set(product(versions, *[(False, True)] * 3))
issued = digest('docs/evidence/native-device-20261228/issued.json')
for row in rows:
    assert row['source'] == issued and row['proof'] == 798
    assert row['opened'] == [32, 16] and row['offline'] is True and row['answer_conflict_stopped'] is True
    assert row['sends'] == ['lost-create', 'key-lookup', 'call-get', 'answer-get', 'answer-get']
    assert row['peer'] == dict(version=versions[row['version']],
                               sends=['call-get', 'call-get', 'call-get', 'answer-create', 'answer-get'],
                               outcomes=['lookup_invalid'] * 3 + ['ResponsePending'])
assert load('isolated-sdk.json') == [index['3.55.1', True, False, True]]
print('rev798: 32 SDK paths, 4 interrupted writes, v6/v7 readers and isolated lookup matched')
