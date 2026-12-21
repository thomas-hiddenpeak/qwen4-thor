"""Check native defaults, source bindings, read guards and resume positions offline."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-sdk-history-numbers-20261222'
BUILD = HERE.parent/'serve-compaction-agents-20261221'
OUTCOMES = dict(delivered='delivered', read='read/Function arguments differ from declaration',
                output='output/Tool result differs from declaration',
                page='page/Inexact function history constraint')


def expected(key, case, python, old):
    name, edit, mode = key.split('/')
    kind = name.split(':')[0]
    stage = case['expected']
    if python and old and edit == 'missing' and kind not in ('required', 'fallback', 'advisory'):
        stage = 'delivered'
    if not python and kind == 'exact':
        if not old:
            stage = 'page'
        elif edit == 'boundary':
            stage = 'delivered'
    reads, terminal, seq = [], False, case['after']
    if stage != 'page':
        reads.append(mode != 'get')
        if mode == 'lookup':
            reads.append(False)
        if mode != 'get':
            terminal = mode != 'lookup' and stage != 'read'
            seq = 6 if terminal else 5 if mode == 'numeric' else 1
    return [reads, OUTCOMES[stage], terminal, seq]


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def check_inputs(cases):
    host = read(HERE/'host-link.json')
    sources = gzip.decompress((BUILD/'review-sources.json.gz').read_bytes())
    assert len(json.loads(sources)) == 1159 and sha256(sources).hexdigest() == host['manifest']
    assert len(host['linked']) == 14 and len(bytes.fromhex(host['binary'])) == 32
    pin = read(BUILD/'review-units-link.json')
    assert all(host[k] == pin[k] for k in ('manifest', 'engine', 'linked'))
    assert host['inputs'] == {'probe.cpp': sha256((cases['BASE']/'probe.cpp').read_bytes()).hexdigest()}
    plans = read(HERE/'native.json.gz')
    assert len(plans) == 90 and set(plans) == {row['name'] for row in cases['plans']()}
    assert all(json.loads(value['raw'])['name'] == name for name, value in plans.items())
    before, after = (read(HERE/f'nested-{kind}.json') for kind in ('first', 'final'))
    assert len(before) == len(after) == 12
    for line, valid in runpy.run_path(str(HERE/'nested.py'))['rows']():
        name = json.loads(line)['name']
        native = before[name]['native']
        assert native == after[name]['native']
        if name == 'definitions':
            assert native.endswith('keyword outside the supported schema dialect')
            continue
        if valid:
            assert native == 'strict'
        else:
            assert native.endswith('duplicate mathematical enum value')
        if name != '$defs':
            assert after[name]['inferred_strict'] is valid
            assert before[name]['inferred_strict'] is (not name.endswith('-zero'))
    previous = read(PRIOR/'readback.json')
    info = read(HERE/'readback.json')
    assert info['previous_archive_sha256'] == previous['final_archive_sha256'] != info['final_archive_sha256']
    assert len(info['files']) == 8 and info['files'].keys() == previous['files'].keys()
    assert sorted(p for p, h in info['files'].items() if previous['files'][p] != h) == info['changed'] == [
        'tools/serve_responses/stream_client.py']
    pages = read(HERE/'pages.json')
    assert pages['old'] == read(PRIOR/'pages.json')['new']
    assert pages['old'].keys() == pages['new'].keys() == {
        'tools/serve_responses/write_client.' + lang for lang in ('mjs', 'py')}
    assert [p for p, h in pages['new'].items() if pages['old'][p] != h] == [
        'tools/serve_responses/write_client.mjs']
    for path, digest in (info['files'] | pages['new']).items():
        assert sha256((ROOT/path).read_bytes()).hexdigest() == digest, path


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    cases = runpy.run_path(str(HERE/'cases.py'))
    check_inputs(cases)
    plan = dict(cases['cases']())
    assert len(plan) == 524 and sum(case['beta'] for case in plan.values()) == 262
    assert sha256(json.dumps(plan).encode()).hexdigest() == (
        '591dada26e965ee4dd94d8c34f0f71f54c8ad77a4f138ac62e8218e8c6609e67')
    versions = runpy.run_path(str(HERE/'collect.py'))['TAGS']
    transitions = Counter()
    for side in ('old', 'new'):
        data = read(HERE/(side+'.json.gz'))
        assert set(data) == set(versions)
        counts = Counter()
        for tag, result in data.items():
            python = tag.startswith('python-')
            assert result.pop('tag') == tag
            assert set(result) == ({'sync', 'asynchronous'} if python else {'node'})
            for run in result.values():
                assert run.keys() == plan.keys()
                for key, row in run.items():
                    want = expected(key, plan[key], python, side == 'old')
                    assert json.dumps(row) == json.dumps(want), (side, tag, key, row, want)
                    stage = row[1].split('/')[0]
                    counts[stage] += 1
                    final = expected(key, plan[key], python, False)[1].split('/')[0]
                    if stage != final:
                        transitions[stage, final] += 1
        assert counts == (dict(delivered=2088, read=2172, output=884, page=96) if side == 'new'
                          else dict(delivered=3192, read=1148, output=900))
        print(side, counts)
    assert transitions == {('delivered', 'read'): 1056, ('delivered', 'page'): 48,
                           ('output', 'page'): 16, ('read', 'page'): 32}
    print('paired outcomes', transitions)
