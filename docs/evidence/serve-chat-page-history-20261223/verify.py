"""Verify the two archived native histories and both SDK result sets offline."""
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.serve_audit import stored_write_matrix as audit


def native(stage):
    return [audit.bound_record(HERE.parent, stage, name + '.json.gz') for name in ('requests', 'wire')]


def check():
    requests, wire = native(audit.GUARD)
    audit.guarded_writes(requests, wire)
    audit.check_history(*native(audit.CREATION))
    for stage, actions in ((audit.GUARD, {'stale-detail', 'stale-messages', 'stale-post',
                                        'stale-lookup', 'stale-erase'}),
                           (audit.CREATION, {'stale-first-detail', 'stale-key'})):
        calls, bodies = (requests, wire) if stage == audit.GUARD else native(stage)
        refusals = [row for row in calls if row['name'] in actions]
        assert len(refusals) == len(actions) == len({row['name'] for row in refusals})
        for row in refusals:
            name = row['name']
            assert row['status'] == 409 and row['retry'] == ['false']
            code = 'stored_write_outcome_unknown' if name == 'stale-key' else audit.STALE
            assert json.loads(bodies[name + '.wire'])['error']['code'] == code

    wrong_tag = 'stored Chat history changed'
    wrong_page = 'stored message page does not match remaining count'
    expected = {
        'control': ['first-b', 'b'], 'stale': ['stale', 'a'],
        'copy-tag': ['stale', 'a'], 'wire-tag': [wrong_tag, 'a'], 'drop-tag': [wrong_tag, 'a'],
        'wire-after': [wrong_page, 'b'], 'valid-first': ['first-b', 'b'],
        'valid-last': ['last-b', 'b-after'], 'bad-tag': ['invalid expected stored Chat history ID', 'none'],
    }
    before = {**expected, 'copy-tag': ['first-b', 'b'], 'wire-tag': ['first-b', 'a'],
              'drop-tag': ['first-b', 'a'], 'wire-after': ['last-b', 'b'],
              'valid-first': [wrong_tag, 'b'], 'valid-last': [wrong_page, 'b-after'],
              'bad-tag': ['stale', 'bad']}
    observed = json.loads(gzip.decompress((HERE/'results.json.gz').read_bytes()))
    versions = ['2.8.1', '2.33.0', '3.42.1', '3.55.1']
    for key, results in [('before', before), ('candidate', expected)]:
        assert observed[key] == {'python-'+v: {'version':v, 'sync':results, 'async':results}
                                 for v in versions}
    print('7 native conflicts, 4 Python SDKs, 72 cases per implementation')


if __name__ == '__main__':
    check()
