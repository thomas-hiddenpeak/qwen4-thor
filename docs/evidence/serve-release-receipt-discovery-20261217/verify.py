"""Compare frozen manual and automatic receipt reviews, without running either release."""
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def verify():
    logs = (HERE / 'units.log').read_text()
    assert logs.count(' ... ok\n') == 23 and 'Ran 23 tests in ' in logs and logs.rstrip().endswith('OK')
    data = json.loads(gzip.decompress((HERE/'reports.json.gz').read_bytes()))
    first, manual, new = (data[key] for key in ('base_only', 'manual', 'discovered'))
    assert data['tree'] == '549b019ed48a23d1ff6ed0bebaf3bde747ed2f4f'
    base = (HERE/'base.txt').read_text().strip()
    assert all(x['source_delta']['base_commit'] == base for x in (first, manual, new))
    assert base == '389545e93ecaf46113274932813be566398f22e1'
    tip = (HERE/'tip.txt').read_text().strip()
    assert new['source_commit'] == first['source_commit'] == tip == '8402c5d00bf8a2fdb534b5837d02592b2c6aea78'
    assert manual['source_commit'] == '2e9b5e9ef87f88fdd5b9df595d256273e9acedb4'
    assert len(first['receipts']) == 1
    assert sum(bool(row['references_at_level']) for row in first['source_delta']['inputs'].values()) == 24
    paths = (HERE/'manual-paths.txt').read_text().splitlines()
    assert paths == manual['supplements'] == sorted(new['receipts']) and len(paths) == 10
    assert new['supplements'] == [] and new['groups'] == first['groups']
    assert new['source_delta']['receipts'] == dict(added=paths, modified=[], removed=[])
    for key in ('groups', 'receipts', 'current_input_references'):
        assert new[key] == manual[key]
    assert new['source_delta']['inputs'] == manual['source_delta']['inputs']
    assert len(new['impact']['unchanged_receipts']) == 4
    assert len(new['impact']['changed_input_receipts']) == 6
    assert not new['impact']['changed_artifact_receipts']
    groups = new['impact']['source_inputs']
    assert len(groups['unchanged_receipt']) == 16 and len(groups['reference_only']) == 25
    assert groups['without_level_reference'] == ['docs/serve-master-goals-v2.json']
    names = [name for group in groups.values() for name in group]
    assert len(names) == 42 and sorted(names) == sorted(new['source_delta']['inputs'])
    deployment, = new['impact']['groups']
    assert not deployment['unchanged_receipts']
    detail = json.loads((HERE/'definitions.json').read_bytes())
    assert sorted(detail) == deployment['changed_inputs'] == deployment['outside_group_only']
    for name, row in detail.items():
        assert row['before'] != row['after'] == new['source_delta']['inputs'][name]['after']['sha256']
        if name.endswith('.json'):
            assert row['added'] == dict(stored_chat_list='stored_chat',
                                        stored_chat_messages='stored_chat_message')
        else:
            assert row['added'].strip() == "result[name]['x-q4t-stored-page'] = item"
    print('23 tests. 10 discovered receipts identical to manual review. 42 input paths grouped 16/25/1.')


if __name__ == '__main__':
    verify()
