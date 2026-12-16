"""Run writers to exit, then restore each prefix with an SDK of the other language."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p/'docs/evidence').is_dir())
PRIOR = ROOT/'docs/evidence/serve-tool-policy-resume-20261216'
PROMPT = ROOT/'docs/evidence/serve-prompts-business-20261110/background-replay.wire'
sys.path.insert(0, str(PRIOR))
from matrix import matrix, encode


def samples():
    programs = {k:v for k,v in matrix().items() if v['mode'] == 'resume'}
    origin = programs['resume-same']
    prefixes = {'program':dict(id=origin['id'], request=origin['initial'], wire=origin['prefix'], start=1)}
    suffixes = {}
    for name, row in programs.items():
        assert (row['id'], row['initial'], row['prefix']) == (origin['id'], origin['initial'], origin['prefix'])
        suffixes[name] = dict(source='program', request=row['request'], wire=row['stream'], valid=row['valid'])
    for key, value in [('stream', False), ('text', None)]:
        suffixes['resume-'+key] = dict(source='program', request={**origin['initial'],key:value},
                                      wire=origin['stream'], valid=False)
    frames = [json.loads(line[5:]) for line in PROMPT.read_bytes().splitlines() if line.startswith(b'data:')]
    final = frames[-1]['response']
    assert len(frames) == 31 and final['prompt']['version'] == '1'
    request = dict(prompt=dict(id=final['prompt']['id']), stream=True)
    # The transport broke before the terminal. Re-read all tentative tools from the public point.
    prefixes['prompt'] = dict(id=final['id'], request=request, wire=encode(frames[:-1]), start=2)
    suffixes['prompt-original'] = dict(source='prompt', request=request, wire=encode(frames[3:]), valid=True)
    other = deepcopy(frames[3:])
    other[-1]['response']['prompt']['version'] = '2'
    suffixes['prompt-replaced'] = dict(source='prompt', request=request, wire=encode(other), valid=False)
    return prefixes, suffixes


def run(config, directory, mode):
    prefixes, suffixes = samples()
    labels = sorted(config['sdks'])
    def worker(label, phase, rows):
        location = config['sdks'][label]
        lang, version = label.split('-')
        cmd = ([location, '-IB', HERE/'worker.py', directory, phase, mode] if lang == 'python' else
               [config['node'], HERE/'worker.mjs', directory, phase, mode, location, version])
        out = json.loads(subprocess.check_output(cmd, input=json.dumps(rows).encode(), timeout=60))
        assert out['sdk'] == label and out['result'].keys() == rows.keys()
        return label, out['result']

    def read(label):
        peers = [p for p in labels if p.split('-')[0] != label.split('-')[0]]
        peer = peers[labels.index(label) % len(peers)]
        rows = {}
        for name, suffix in suffixes.items():
            source = suffix['source']
            start, token = exports[peer][source]
            rows[name] = dict(request=suffix['request'], wire=suffix['wire'], id=prefixes[source]['id'],
                              start=start, token=token)
        _, decisions = worker(label, 'read', rows)
        return label, dict(from_sdk=peer, decisions=decisions)

    with ThreadPoolExecutor(max_workers=3) as pool:
        exports = dict(pool.map(lambda name:worker(name, 'write', prefixes), labels))
        assert all(v == exports[labels[0]] for v in exports.values()), 'Cross-runtime checkpoint mismatch'
        results = dict(pool.map(read, labels))
    hashes = {p.name:hashlib.sha256(p.read_bytes()).hexdigest()
              for p in (directory/('stream_client.'+ext) for ext in ('py','mjs','d.mts'))}
    return dict(readers=hashes, exports=exports, results=results)


if __name__ == '__main__':
    config, old, new, output = map(Path, sys.argv[1:])
    installation = json.loads(config.read_bytes())
    results = {}
    for mode, directory in [('numeric',old), ('signed',new)]:
        data = results[mode] = run(installation, directory, mode)
        for name, item in data['results'].items():
            decisions = item['decisions']
            print(mode, name, sum(v[0]=='accept' for v in decisions.values()), decisions['resume-release-direct'][:2])
    with output.open('xb') as stream:
        stream.write(gzip.compress((json.dumps(results, sort_keys=True, separators=(',',':'))+'\n').encode(), mtime=0))
