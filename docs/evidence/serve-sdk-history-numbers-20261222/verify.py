"""Verify per-case outcomes, lookup counts and checkpoint identities offline."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CHANGED = 'Input, generation options, reader mode or tool settings changed on resume'
MISMATCH = 'MCP execution differs from prior receipt'
PY_LOSS = 'Invalid declaration in recovery response'


def expected(key, python, old):
    route, _, change, selector = key.split('/')
    legacy = route == 'input' and selector == 'beta'
    if old:
        if change in ('raw-get', 'raw-page', 'legacy'):
            bad = python and change == 'raw-page'
            return [MISMATCH if bad else 'completed', None, False, 1]
        if change == 'raw-stream':
            return ['completed', 12, True, 1]
        if python and change != 'control':
            if change in ('get', 'receipt', 'changed') and legacy:
                pass
            elif change == 'get':
                return [MISMATCH, None, False, 1]
            else:
                return ['Invalid tool settings', None, False, 0]
    return {
        'number': [CHANGED, 0, False, 0],
        'owner': [CHANGED, 0, False, 0],
        'changed': [MISMATCH, 0, False, 1],
        'get': ['completed', None, False, 1],
        'legacy': [MISMATCH, None, False, 1],
        'raw-get': [PY_LOSS if python else 'Invalid recovery HTTP response', None, False, 1],
        'raw-stream': [PY_LOSS if python else 'Invalid recovery event', 0, False, 1],
        'raw-page': [MISMATCH, None, False, 1] if python else ['Inexact MCP history error', None, False, 0],
    }.get(change, ['completed', 12, True, 1])


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    cases = runpy.run_path(str(HERE/'cases.py'))
    plan = {k: dict(v, plan=list(cases['transport'](v))) for k, v in cases['cases']()}
    assert len(plan) == 112 and sum(row['beta'] for row in plan.values()) == 56
    assert sha256(json.dumps(plan).encode()).hexdigest() == (
        'f39b08740c64ff983378538db4da16252fbb6ee6ed7f7734391af981b857f33d')
    previous = json.loads((cases['BASE']/'readback.json').read_bytes())
    info = json.loads((HERE/'readback.json').read_bytes())
    assert info['previous_archive_sha256'] == previous['final_archive_sha256'] != info['final_archive_sha256']
    assert len(info['files']) == 8 and info['files'].keys() == previous['files'].keys()
    assert sorted(p for p, h in info['files'].items() if previous['files'][p] != h) == info['changed'] == [
        'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    pages = json.loads((HERE/'pages.json').read_bytes())
    assert set(pages['new']) == set(pages['old']) == {
        'tools/serve_responses/write_client.' + lang for lang in ('mjs', 'py')}
    for path, digest in (info['files'] | pages['new']).items():
        assert sha256((ROOT/path).read_bytes()).hexdigest() == digest, path
    versions = runpy.run_path(str(HERE/'collect.py'))['TAGS']
    tokens = {}
    for side in ('new', 'old'):
        data = json.loads(gzip.decompress((HERE/(side+'.json.gz')).read_bytes()))
        assert set(data) == set(versions)
        counts = Counter()
        for tag, result in data.items():
            python = tag.startswith('python-')
            assert result.pop('version') == tag.split('-')[1]
            assert set(result) == ({'sync', 'asynchronous'} if python else {'node'})
            for run in result.values():
                assert run.keys() == plan.keys()
                for key, row in run.items():
                    want = expected(key, python, side == 'old')
                    assert len(row) == 5 and json.dumps(row[:4]) == json.dumps(want), (side, tag, key, row)
                    token = row[-1]
                    if want[1] is not None:
                        assert len(bytes.fromhex(token)) == 32
                        assert tokens.setdefault(key, token) == token
                        counts['checkpoints'] += 1
                    else:
                        assert token is None
                    accept = row[0] == 'completed'
                    valid = expected(key, python, False)[0] == 'completed'
                    counts['correct' if valid == accept else 'accepted' if accept else 'rejected'] += 1
        print(side, counts)
        assert counts == (dict(correct=1120, checkpoints=880) if side == 'new' else
                          dict(correct=640, accepted=128, rejected=352, checkpoints=336))
    assert len(tokens) == 88
