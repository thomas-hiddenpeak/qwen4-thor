"""Check native plan equivalence with the published migration helper."""
from base64 import b64decode
import gzip
import json
import subprocess
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OLD = HERE.parent/'serve-chat-nested-history-20261214'
STRICT = HERE.parent/'serve-legacy-strict-20261214'
sys.path[:0] = [str(OLD), str(ROOT)]
from compare import digest, encode, plans as sorted_plans, read, schemas
from tools.examples.legacy_tools import migrate_legacy_functions
from tools.examples.chat_client import dump_json
from tools.serve_protocol.cases import cases


def inputs():
    prior = read(STRICT/'observed.json.gz')
    data = {}
    for name in ['legacy/concurrent', 'legacy-conflict-parallel']:
        assert prior[name]['native']['error']['param'] == 'parallel_tool_calls'
        data[name] = prior[name]['request']
    for case in cases():
        if case['id'].startswith('legacy-parallel-'):
            data[case['id']] = json.loads(case['fixture']['raw'])
    for row in read(HERE/'http.json.gz')['exchanges']:
        data['real/'+row['name']] = json.loads(b64decode(row['request'], validate=True))
    return data


def ordered_plans(binary, rows):
    # Keep the original member order of the tool declaration in the template.
    raw = ''.join(dump_json(item)+'\n' for item in rows.values()).encode()
    output = subprocess.check_output([binary], input=raw, timeout=30)
    return dict(zip(rows, map(json.loads, output.splitlines()), strict=True))


def observe(before, after, official, package, plans=ordered_plans):
    assert digest(before) == read(OLD/'planner.json')['program']
    assert digest(after) == read(HERE/'planner.json')['program']
    checks = schemas(official, package)
    del checks['profile']
    rows = inputs()
    baseline = {k:json.loads(dump_json(migrate_legacy_functions(v))) for k,v in rows.items()}
    serial = {k:dict(v, parallel_tool_calls=False) for k,v in rows.items()}
    omitted = {k:{q:a for q,a in v.items() if q != 'parallel_tool_calls'} for k,v in rows.items()}
    old, new = plans(before, rows), plans(after, rows)
    modern = plans(before, baseline)
    previous = plans(before, omitted)
    same = plans(after, serial)
    default = plans(after, omitted)
    return {k:dict(before=old[k], current=new[k], modern=modern[k],
                   previous_default=previous[k], serial=same[k], omitted=default[k],
                   schemas={key:c.is_valid({'request':v} if key == 'preflight' else v)
                            for key,c in checks.items()}) for k,v in rows.items()}


if __name__ == '__main__':
    sorted_keys = '--sorted' in sys.argv
    data = observe(*map(Path, sys.argv[1:5]), sorted_plans if sorted_keys else ordered_plans)
    for key, row in data.items():
        print(key, row['before'].get('error',{}).get('param'),
              [k for k,v in row['schemas'].items() if not v],
              row['current'] == row['modern'], row['previous_default'] == row['serial'] == row['omitted'])
    # A sorted control includes both the same structure and the changed prompt.
    path = HERE/('sorted.json.gz' if sorted_keys else 'pairs.json.gz')
    packed = gzip.compress(encode(data).encode(), mtime=0)
    if path.exists():
        assert read(path) == data
    else:
        path.write_bytes(packed)
