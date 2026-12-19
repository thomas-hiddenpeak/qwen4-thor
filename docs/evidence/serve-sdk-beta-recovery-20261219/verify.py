"""Validate the immutable wire evidence, independent helper identities, and both CSVs."""
from collections import Counter
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
from cases import fixtures
from tools.serve_audit import sdk_recovery_matrix as matrix
from tools.serve_audit import stored_write_matrix as recovery


def read(path):
    return json.loads(path.read_bytes())


def check_files():
    current = read(HERE/'readback.json')
    previous = read(HERE.parent/'serve-conversation-public-shapes-20261218/readback.json')
    assert current['previous_archive_sha256'] == previous['final_archive_sha256']
    assert current['files'].keys() == previous['files'].keys()
    changed = {p for p, sha in current['files'].items() if previous['files'][p] != sha}
    assert set(current['changed']) == changed == {
        'tools/serve_responses/stream_client.'+suffix for suffix in ('mjs', 'py', 'd.mts')}
    for source, sha in current['files'].items():
        assert sha256((ROOT/source).read_bytes()).hexdigest() == sha
    files = read(HERE/'helpers.json')
    assert files['previous'] == read(HERE.parent/recovery.BATCH_RECEIPTS/'files.json')
    assert files['previous'].keys() == files['current'].keys()
    for name, sha in files['current'].items():
        assert sha256((ROOT/'tools/serve_responses'/name).read_bytes()).hexdigest() == sha
        assert (sha == files['previous'][name]) == name.endswith('.d.mts')


def check_baseline(data):
    cases = fixtures()['rows']
    assert len(cases) == 42 and all(r['action'] == 'resume' for r in cases[31:])
    old, new = data['old'], data['new']
    assert old.keys() == new.keys()
    counts = Counter()
    for sdk, before in old.items():
        after = new[sdk]
        assert before.keys() == after.keys() and before['version'] == after['version']
        for mode in before.keys() - {'version'}:
            assert len(before[mode]) == 31 and len(after[mode]) == len(cases)
            for i, row in enumerate(before[mode]):
                name, api, outcome, attempts = row
                other = after[mode][i]
                assert [name, api] == other[:2] and name == cases[i]['name']
                if not cases[i]['beta']:
                    assert row == other
                    counts['ordinary'] += 1
                elif name in ('items', 'next'):
                    assert outcome == 'page' and len(attempts) == 1
                    sent = attempts[0][1]
                    if sdk == 'python-2.8.1':
                        assert sent+'&beta=true' == other[3][0][1]
                        counts['page_dropped_query'] += 1
                    else:
                        assert sent.count('beta=true') == 1
                        counts['page'] += 1
                elif sdk.startswith('python-') or i >= 26:
                    assert outcome == 'blocked' and attempts == []
                    counts['blocked'] += 1
                else:
                    assert outcome == other[2] and len(attempts) == 1
                    before_target = attempts[0][1]
                    assert 'beta=' not in before_target
                    assert before_target.partition('?')[0] == other[3][0][1].partition('?')[0]
                    counts['ignored'] += 1
    assert counts == dict(ordinary=50, blocked=202, ignored=38, page_dropped_query=4, page=16)


def check_tables(data):
    events = recovery.with_beta_recovery(clients=data['new'], posts=data['post'])
    assert events.encode() == (HERE/'matrix.csv').read_bytes()
    rows = list(csv.DictReader(io.StringIO(events)))
    assert len(rows) == 3704
    additions = rows[2774:]
    assert all(r['source'] == 'offline_variant' and r['http_attempts'] == '1'
               and r['retry_counts'] == '0' and r['evidence'] == HERE.name for r in additions)
    assert sum(r['operation'].startswith('resume_') for r in additions) == 110
    assert Counter(r['outcome'] for r in additions[:420]) == {
        '200/completed': 200, '200/page': 20, '307': 48, 'redirect_error': 12,
        'disconnect': 40, '503': 30, '404/object_not_found': 20, '429': 10,
        '409/stored_write_outcome_unknown': 10, 'rejected': 30}
    assert Counter(r['outcome'] for r in additions[420:]) == {
        '307': 136, 'redirect_error': 34, '503': 170, 'disconnect': 170}
    sdk = matrix.join(observations=events, **matrix.inputs())
    assert sdk.encode() == (HERE/'sdk.csv').read_bytes()
    report = matrix.summary(sdk)
    assert report == read(HERE/'summary.json')
    assert (report['sdk_rows'], report['with_observations'], report['single_attempt_only']) == (1434, 828, 120)
    assert (report['beta_rows'], report['beta_observations']) == (42, 360)
    assert not report['declared_non_get_without_observations']
    assert all(r['publication_revision'] == '794' for r in csv.DictReader(io.StringIO(sdk)))


if __name__ == '__main__':
    assert HERE.name == recovery.BETA_RECOVERY
    check_files()
    data = recovery.bound_record(HERE.parent, HERE.name, 'results.json.gz')
    check_baseline(data)
    check_tables(data)
    print('Verified 310 historical controls, 930 offline observations, 3,704 rows and 1,434 SDK combinations.')
