"""Check offline SDK results against expected associations, cuts and the independent schema replay."""
from collections import Counter
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
from turns import cuts, full, key, page, PRIOR
from tools.examples.chat_client import restore_stored_messages

SDK = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1'}


def load(folder):
    return json.loads(gzip.decompress((folder / 'observations.json.gz').read_bytes()))


now, prior = load(HERE), load(PRIOR)
assert (HERE / 'base.txt').read_text().strip() == '83f5e30530695a826b75d3cee1645fbac261ee11'
previous = json.loads((PRIOR / 'change-validation.json').read_bytes())['inputs']
assert len(now['base_sources']) == 2
for path, digest in now['base_sources'].items():
    assert digest == previous[path]
for current, old in [('http', 'after'), ('history', 'regression'), ('count', 'regression-counted')]:
    assert now[current] == prior[old]
assert sum(r['gets'] for name in ('http', 'history', 'count') for r in now[name].values()) == 236

replay = json.loads((HERE / 'replay.json').read_bytes())
checks = {}
for order in ('asc', 'desc'):
    for label, _, _, _, valid in cuts():
        checks[order + '-' + label] = True if valid else 'ValueError'
assert Counter(checks.values()) == {True: 24, 'ValueError': 40}
assert replay['pages'] == checks

# These mismatches can only be resolved by joining the pages. The helper
# must read all of them before it can reject a cross-page result.
joined_only = {1: {'duplicate-result', 'extra-result', 'legacy-interrupted',
                   'legacy-mismatch', 'swapped-id', 'tool-interrupted'},
               2: {'extra-result', 'swapped-id'}, 6: set()}
# Other failures stop at the first page with sufficient visible evidence.
stop_at = {1: {'duplicate-id': 2, 'legacy-missing': 2, 'missing-value': 2},
           2: {'duplicate-result': 2, 'tool-interrupted': 2}, 6: {}}
requests, complete = [], {}
for label, rows, valid in full():
    for size in (1, 2, 6):
        name = label + '-' + str(size)
        pages = [page(rows, i, min(i + size, len(rows)))[1] for i in range(0, len(rows), size)]
        if valid or label in joined_only[size]:
            requests.extend([name] * len(pages))
            try:
                result = restore_stored_messages(key, pages, expected_count=len(rows))
            except ValueError as exc:
                assert not valid and type(exc).__name__ == 'ProtocolError'
                complete[name] = 'ProtocolError'
            else:
                assert valid and [i['role'] for i in result] == [i['role'] for i in rows]
                complete[name] = True
        else:
            requests.extend([name] * stop_at[size].get(label, 1))
            complete[name] = 'ValueError'
assert len(requests) == 102 and len(complete) == 57 and sum(v is True for v in complete.values()) == 15
assert replay['histories'] == complete and replay['requests'] == requests
for stage, outcomes, sequence in [('before', dict.fromkeys(checks, True), list(checks)),
                                  ('after', checks, list(checks)), ('complete', complete, requests)]:
    assert set(now[stage]) == SDK
    for sdk, observation in now[stage].items():
        assert observation == dict(version=sdk.split('-')[1], decisions=outcomes, gets=len(sequence),
                                   requests=sequence), (stage, sdk)
for suite, count in [('contract', 16), ('history_association', 22), ('stored_history', 13)]:
    log = now['logs']['test_' + suite + '.py.log']
    assert f'Ran {count} tests' in log and log.endswith('\nOK\n')
    assert 'skipped' not in log and 'FAILED' not in log
print('51 contracts. Four SDKs, 96 valid pages and 160 newly rejected. '
      '60 histories restored and 168 rejected. All 236 prior reads unchanged.')
