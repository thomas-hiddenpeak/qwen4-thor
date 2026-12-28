"""Compare signed cursor encodings and resume across languages using a public fixture key."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
FIXTURE = HERE.parent / 'serve-response-checkpoint-identity-20261221'


def invoke(root, language, vectors, saved=None):
    command = [sys.executable, '-IB', FIXTURE/'vector.py'] if language == 'py' else ['node', FIXTURE/'vector.mjs']
    data = dict(vectors=vectors)
    if saved is not None:
        data['saved'] = saved
    return json.loads(subprocess.check_output([*command, root], input=json.dumps(data).encode()))


def run(old, new):
    assert __debug__
    base = runpy.run_path(str(FIXTURE/'scenarios.py'))['vectors']()
    # Include sparse prompt metadata and fully populated project responses.
    expanded = {}
    for mode in ('enabled', 'disabled'):
        for name, vector in deepcopy(base).items():
            vector['body']['image'] = dict(context_compression=mode)
            for frame in vector['prefix']:
                if 'response' in frame:
                    frame['response']['image'] = vector['body']['image']
            expanded[mode+'/'+name] = vector
    previous = invoke(old, 'py', base)
    assert previous == invoke(old, 'js', base)
    for language in ('py', 'js'):
        assert previous == invoke(new, language, base, previous)
        assert previous == invoke(new, language, base)
    py, js = (invoke(new, language, expanded) for language in ('py','js'))
    assert py == js == invoke(new, 'py', expanded, js) == invoke(new, 'js', expanded, py)
    assert len(previous) == 12 and len(py) == 24
    assert all(value.startswith('q4t_rc4.') for value in py.values())
    rows = {name:dict(version=value.split('.')[0], size=len(value), sha256=sha256(value.encode()).hexdigest())
            for name, value in {**previous, **py}.items()}
    assert max(row['size'] for row in rows.values()) <= 512
    print(json.dumps(rows, indent=2, sort_keys=True))


if __name__ == '__main__':
    run(*sys.argv[1:])
