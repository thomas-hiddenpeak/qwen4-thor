"""Check the immutable offline MCP target and parameter observations."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PLAN = HERE.parent / 'serve-public-search-callers-20261221'


def read(name):
    return gzip.decompress((HERE / (name + ".gz")).read_bytes()).decode()


def verify():
    assert __debug__
    link = json.loads((PLAN / 'final-after-link.json').read_bytes())
    assert link['inputs']['probe.cpp'] == sha256((PLAN / 'probe.cpp').read_bytes()).hexdigest()
    assert link['binary'] == 'fd2370bdf2977041e338e5f788d10ab992b7d998cecb800a8597b704530b7002'
    rows = list(runpy.run_path(str(HERE / 'cases.py'))['cases']())
    expected = {key: ok for key, ok, _ in rows}
    assert len(expected) == len(rows) == 119 and sum(expected.values()) == 47
    lines = read('inputs.jsonl').splitlines()
    assert lines == [json.dumps(obj, separators=(",", ":")) for _, _, obj in rows]
    assert len(set(lines)) == len(rows)
    plans = read('ready.txt').splitlines()
    assert len(plans) == 4*len(rows)
    for i, (key, ok, _) in enumerate(rows):
        group = plans[4*i:4*i+4]
        assert len(set(group)) == 1 and (group[0] == 'OK') == ok, key
        if not ok:
            assert group[0].split()[0] in (
                'invalid_request', 'invalid_mcp_schema', 'mcp_catalog_capacity')
    channels = {'responses', 'input_tokens'} | {
        bundle + mode + root for bundle in ('', 'bundle/')
        for mode in ('', 'agent_history_') for root in ('response_create', 'input_tokens_request')}
    for file, count in (('before.json', 70), ('after.json', 0)):
        results = json.loads(read(file))
        assert results.keys() == channels
        for label, flags in results.items():
            assert flags.keys() == expected.keys() and all(type(x) is bool for x in flags.values())
            assert all(flags[key] for key in expected if expected[key]), label
            if file == 'before.json':
                assert {k for k, accepted in flags.items() if not accepted} == {'Gmail', 'unknown'}
            assert sum(flags[key] for key in flags if not expected[key]) == count, label
        print(file, len(expected), "requests, 4 native modes, 10 local surfaces,", count, "false accepts each")


if __name__ == "__main__":
    verify()
