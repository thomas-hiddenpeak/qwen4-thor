"""Replay the recorded rev794 delta and check the current delivery map."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci import release_evidence as evidence


def read(name):
    return json.loads((ROOT/name).read_bytes())


def verify():
    report = json.loads(gzip.decompress((HERE/'impact.json.gz').read_bytes()))
    assert report['source_delta']['base_commit'] == '9d895dd79f1b03821ebcbd4745f3c8f616abc36c'
    assert report['source_commit'] == 'cd883efaa028f56cb1400f3e0d73e865e4001ce7'
    assert evidence.impact(report) == report['impact']
    ungrouped = set(report['impact']['ungrouped_l2_receipts'])
    decisions = read(HERE/'channels.json')
    prior = set(decisions['primary_and_continuity'])
    examples = set(decisions['project_examples'].values())
    prompt = decisions['native_prompt']['1403']
    assert len(prior) == 3 and len(examples) == 22
    assert not prior & examples and prompt not in prior | examples
    assert ungrouped == prior | examples | {prompt}
    for name in ungrouped:
        assert sha256((ROOT/name).read_bytes()).hexdigest() == report['receipts'][name]['sha256']
        assert read(name)['level'] == 2

    grouped = {p for group in report['groups'] for p in group['receipts']}
    native = {p: item for p, item in report['source_delta']['inputs'].items()
              if item['level'] == 2 and p.startswith(('src/', 'include/'))}
    missing = {p for p, item in native.items() if grouped.isdisjoint(item['references_at_level'])}
    assert missing == {'include/q4t/server/prompt_registry.h', 'src/server/chat_http.cpp',
                       'src/server/prompt_internal.h', 'src/server/prompt_registry.cpp',
                       'src/server/prompt_template.cpp'}
    assert all(native[p]['references_at_level'] == [prompt] for p in missing)
    queue = read(evidence.GOALS)['execution_queue']
    assert queue['source_condition_version'] == 2
    current = evidence.deployment_conditions(queue, read('docs/'+queue['registration']), read)
    required = {p for group in current for p in evidence.receipts(group)}
    assert required == grouped | {prompt}
    case, = [row for row in current if '1403' in row.get('source_cases', {})]
    assert case['source_cases']['1403'] == prompt.removeprefix('docs/')
    assert case['package_status'] == 'source_qualified_not_in_registered_pair'
    assert not (examples | prior) & required
    separate = {str(v['issue']): v['delivery_channel'] for v in queue.values()
                if isinstance(v, dict) and 'delivery_channel' in v}
    assert separate.pop('936') == 'standalone_readers'
    assert len(separate) == 8 and set(separate) <= decisions['project_examples'].keys()
    assert set(separate.values()) == {'source_example'}
    print('Mapped five native files to #1403. Kept 22 project examples and three rev794 records separate.')


if __name__ == '__main__':
    assert not sys.flags.optimize
    verify()
