"""Check recorded deliveries and optionally replay one reader from its archive."""
from collections import Counter
from hashlib import sha256
import gzip
import io
import json
from pathlib import Path
import runpy
import sys
import tarfile
import tempfile
from urllib.parse import parse_qsl, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
VERSIONS = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
            'node-6.34.0', 'node-7.47.0'}


def verify():
    samples = runpy.run_path(str(HERE/'cases.py'))['cases'](ROOT)
    assert len(samples) == 88
    before, after = [json.loads(gzip.decompress((HERE/(k+'.json.gz')).read_bytes()))
                     for k in ('before', 'after')]
    assert set(before) == set(after) == VERSIONS
    counts = Counter()
    for name, batch in after.items():
        modes = {'node'} if name.startswith('node-') else {'sync', 'async_'}
        assert set(batch) == set(before[name]) == modes | {'version'}
        assert batch['version'] == before[name]['version'] == name.split('-')[1]
        for mode in modes:
            logs, old = batch[mode], before[name][mode]
            assert set(logs) == set(old) == {k+'/'+b for k in samples for b in '01'}
            for key, row in logs.items():
                label, beta = key.split('/')
                case = samples[label]
                stream = case['offset'] is not None
                rid = (case['payload'][-1]['response'] if stream else case['payload'])['id']
                outcome, pos, terminal, urls = row
                assert urls == old[key][3] and len(urls) == 1
                route = urlsplit(urls[0])
                assert (route.scheme, route.netloc, route.path) == ('https', 'q4t.invalid', '/v1/responses/'+rid)
                query = [('beta', 'true')] if beta == '1' else []
                if stream:
                    query += [('stream', 'true'), ('starting_after', str(min(1, case['offset']-1)))]
                assert sorted(parse_qsl(route.query, keep_blank_values=True)) == sorted(query)
                if case['answer']:
                    assert outcome == 'accepted' and row == old[key]
                    assert terminal is stream and pos == (15 if stream else None)
                    counts['accepted'] += 1
                else:
                    assert outcome in ('Tool call differs from terminal', 'Conflicting tool event identity',
                                       'Conflicting tool argument event', 'Invalid tool call identity or payload',
                                       'Unexpected owner on a client tool call')
                    assert terminal is False and pos == (1 if stream else None)
                    counts['blocked' if old[key][0]=='accepted' else 'already_rejected'] += 1
    assert counts == {'accepted':480, 'blocked':1120, 'already_rejected':160}
    print('SDK replay', dict(counts))
    return samples, after


def replay(archive, sdk, proof):
    sys.path.insert(0, str(ROOT))
    from tools.ci import client_handoff
    source = Path(archive).resolve()
    raw = source.read_bytes()
    client_handoff.verify_archive(io.BytesIO(raw), proof['final_archive_sha256'], proof['files'])
    samples, results = verify()
    collect = runpy.run_path(str(HERE/'trace.py'))['collect']
    with tempfile.TemporaryDirectory(dir=source.parent) as temp:
        root = Path(temp)
        with tarfile.open(fileobj=io.BytesIO(raw)) as package:
            for path, digest in proof['files'].items():
                b = package.extractfile(path).read()
                assert sha256(b).hexdigest() == digest
                (root/path).parent.mkdir(parents=True, exist_ok=True)
                (root/path).write_bytes(b)
        actual = collect(HERE, root, json.loads(Path(sdk).read_bytes()), samples)
        assert actual == results
        assert set(proof['files']) == {s.relative_to(root).as_posix() for s in root.rglob('*') if s.is_file()}
        print(len(proof['files']), 'archive files matched all 1760 SDK outcomes')


if __name__ == '__main__':
    assert not sys.flags.optimize
    verify()
