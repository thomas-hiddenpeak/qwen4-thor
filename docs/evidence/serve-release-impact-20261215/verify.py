"""Check archived observations without requiring full history or running old code."""
from collections import Counter
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path.insert(0, str(root))
from tools.ci import check_change, release_evidence


def verify_modes():
    before = json.loads((here / 'before.json').read_bytes())
    after = json.loads((here / 'after.json').read_bytes())
    assert before.keys() == after.keys() == {'name', 'proof'}
    for key, row in before.items():
        assert row == dict(same_blob=True, source_mode='100644', head_mode='100755',
                           inputs=[], artifacts=[], references={})
        assert after[key].items() >= {k: row[k] for k in ('source_mode', 'head_mode', 'same_blob')}.items()
    name = 'tools/name [one].py'
    assert after['name']['inputs'] == [name] and after['name']['references'] == {name: []}
    assert after['proof']['artifacts'] == ['docs/evidence/one/verify.py']
    (root / 'build').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root / 'build') as tmp:
        replay = subprocess.check_output(
            [sys.executable, '-IB', str(here / 'mode_probe.py')], cwd=root,
            env=dict(os.environ, TMPDIR=tmp))
    assert json.loads(replay) == after


def verify_report():
    with gzip.open(here / 'impact.json.gz') as stream:
        report = json.load(stream)
    assert report['source_commit'] == (here / 'base.txt').read_text().strip()
    records = report['receipts']
    assert len(report['groups']) == 12 and len(report['supplements']) == 2
    paths = {p for group in report['groups'] for p in group['receipts']}
    assert paths.union(report['supplements']) == set(records)
    assert len(records) == 54 and sum(r['artifacts'] for r in records.values()) == 1219
    assert all(not row['changed_artifacts'] for row in records.values())
    impact = report['impact']
    assert impact == release_evidence.impact(report)
    intact = {p for p, row in records.items() if not row['changed_inputs']}
    assert len(intact) == 1 and intact == set(impact['unchanged_receipts'])
    assert set(impact['changed_input_receipts']) == records.keys() - intact
    names = {n for row in records.values() for n in row['changed_inputs']}
    assert len(names) == 103 and names == impact['inputs'].keys()
    assert Counter(map(check_change.level_for, names)) == {1: 37, 2: 66}
    for name, row in impact['inputs'].items():
        candidates = report['current_input_references'][name]
        refs = {p for p in candidates if records[p]['level'] >= check_change.level_for(name)}
        assert refs and refs == set(row['references_at_level'])
        assert all(name not in records[p]['changed_inputs'] for p in refs)
        assert refs & intact == set(row['unchanged_at_level'])
    assert sum(not v['unchanged_at_level'] for v in impact['inputs'].values()) == 82
    outside = set()
    for group, view in zip(report['groups'], impact['groups'], strict=True):
        own = group['receipts']
        changed = {n for p in own for n in records[p]['changed_inputs']}
        assert view['condition'] == group['condition'] and set(view['changed_inputs']) == changed
        assert not view['without_level_reference'] and not view['changed_artifacts']
        others = {n for n in changed if not set(impact['inputs'][n]['references_at_level']) & set(own)}
        assert others == set(view['outside_group_only'])
        outside.update(others)
    assert len(outside) == 32


verify_modes()
verify_report()
log = (here / 'tests.log').read_text()
assert 'Ran 14 tests in ' in log and log.rstrip().endswith('OK')
print('L1 release review: 2 mode changes, 12 groups, 54 receipts, 103 changed inputs')
