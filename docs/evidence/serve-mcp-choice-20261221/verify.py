"""Check the immutable offline MCP selector and planner observations."""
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
    assert len(expected) == len(rows) == 117 and sum(expected.values()) == 47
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
                'invalid_mcp_binding', 'invalid_output_constraint', 'invalid_request',
                'mcp_binding_capacity', 'mcp_catalog_capacity', 'tool_resource_exhausted')
    channels = {'responses', 'input_tokens'} | {
        bundle + mode + root for bundle in ('', 'bundle/')
        for mode in ('', 'agent_history_') for root in ('response_create', 'input_tokens_request')}
    for file, count in (('before.json', 67), ('after.json', 0)):
        results = json.loads(read(file))
        assert results.keys() == channels
        for label, flags in results.items():
            assert flags.keys() == expected.keys() and all(type(x) is bool for x in flags.values())
            assert all(flags[key] for key in expected if expected[key]), label
            assert sum(flags[key] for key in flags if not expected[key]) == count, label
        print(file, len(expected), "requests, 4 native modes, 10 local surfaces,", count, "false accepts each")

    module = runpy.run_path(str(HERE / 'refresh.py'))
    extra = list(module['cases']())
    all_cases = {key: ok for key, ok, _ in extra}
    expected = {k: v for k, v in all_cases.items() if not k.startswith('private-')}
    assert len(extra) == len(all_cases) == 30 and sum(all_cases.values()) == 14
    assert len(expected) == 20 and sum(expected.values()) == 9
    fixed = [(ok, module['raw'](obj)) for k, ok, obj in extra if k.startswith(('minimum-', 'annotations-'))]
    assert len(fixed) == 6 and read('fixed.jsonl').splitlines() == [raw for _, raw in fixed]
    plans = read('fixed.txt').splitlines()
    assert len(plans) == 24
    for i, (ok, _) in enumerate(fixed):
        group = plans[4*i:4*i+4]
        assert len(set(group)) == 1
        assert group[0] == 'OK' if ok else group[0].startswith('invalid_mcp_binding ')
    for stage in ('before', 'after'):
        results = json.loads(read('refresh-' + stage + '.json'))
        assert results.keys() == channels
        for values in results.values():
            assert values.keys() == expected.keys() and all(type(v) is bool for v in values.values())
            assert values == (dict.fromkeys(expected, False) if stage == 'before' else expected)
    for stage in ('before', 'after'):
        results = json.loads(read('private-' + stage + '.json'))
        assert results.keys() == channels
        for values in results.values():
            assert values.keys() == all_cases.keys() and all(type(v) is bool for v in values.values())
            assert values == (dict.fromkeys(all_cases, False) | expected if stage == 'before' else all_cases)
    print("30 review cases, 6 fixed listings x 4 native modes, 9 + 5 false rejects corrected per surface")


if __name__ == "__main__":
    verify()
