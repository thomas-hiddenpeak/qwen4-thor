"""Check SDK operations, original keys and marked bodies before accepting recovered data."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys
from urllib.parse import parse_qsl, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BUILD = runpy.run_path(str(HERE / 'cases.py'))
BASE = BUILD['BASE']
PRIOR = runpy.run_path(str(BASE / 'verify.py'))
DATA = HERE / 'observed.json.gz'


def canonical(row):
    return json.dumps(row, sort_keys=True, separators=(',', ':')).encode()


def collect(cases, sdk):
    payload = canonical(cases)

    def run(name):
        args = ([sdk[name], '-IB', HERE/'client.py', ROOT] if name.startswith('python-') else
                ['node', HERE/'client.mjs', ROOT, sdk[name]])
        return json.loads(subprocess.check_output(args, input=payload, timeout=75))

    versions = PRIOR['VERSIONS']
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(versions, pool.map(run, versions), strict=True))


def check(samples, records):
    counts, requests, errors = Counter(), Counter(), []
    assert records.keys() == set(PRIOR['VERSIONS'])
    for version, client in records.items():
        assert client['version'] == version.split('-')[1]
        for mode in (['node'] if version.startswith('node-') else ['sync', 'async_']):
            results = client[mode]
            assert len(results) == len(samples)*2
            for label, sample in samples.items():
                for beta in (False, True):
                    name = ('beta-' if beta else '') + label
                    value, actions = results[name]
                    stage = sample['outcome']
                    if (value != (sample['answer'] if stage == 'answer' else stage)
                            or len(actions) != sample['calls']):
                        errors.append((version, mode, name, stage, str(value)[:30], len(actions), sample['calls']))
                        continue
                    counts[stage] += 1
                    for idx, (method, path, key, body) in enumerate(actions):
                        parsed = urlsplit(path)
                        assert not (parsed.scheme or parsed.netloc or parsed.fragment)
                        expected = {'beta':'true'} if beta else {}
                        if idx == 0:
                            assert method == 'POST' and parsed.path == '/v1/responses'
                            assert key == sample['key']
                            assert canonical(body) == canonical(dict(sample['body'], q4t_replay_only=True)), (version, name)
                        else:
                            assert method == 'GET' and key is None and body is None
                            assert parsed.path == '/v1/responses/' + sample['rid'] + '/input_items'
                            expected.update(order='asc', limit=str(sample['limit']))
                            if idx > 1:
                                expected['after'] = sample['pages'][idx-2]['last_id']
                        assert sorted(parse_qsl(parsed.query, keep_blank_values=True)) == sorted(expected.items())
                        requests[method] += 1
    assert not errors, (len(errors), errors[:6])
    print(sum(counts.values()), dict(counts), dict(requests))
    assert counts == dict(answer=420, rejected=580, disconnect=80, pending=40, conflict=20)
    assert requests == dict(POST=920, GET=1580)


def verify_existing(sdk):
    # Replay the affected known-ID reader with the exact same SDK cases.
    archive = json.loads(gzip.decompress(PRIOR['DATA'].read_bytes()))
    cases = PRIOR['BUILD']['cases']()
    PRIOR['verify'](archive['records'], cases)
    old = PRIOR['PREVIOUS']
    if sdk:
        assert canonical(old['collect'](cases, sdk)) == canonical(archive['records'])
    previous = json.loads(gzip.decompress(old['DATA'].read_bytes()))
    cases = PRIOR['BUILD']['SPLIT']['cases']()
    old['verify'](previous, cases)
    if sdk:
        assert canonical(old['collect'](cases, sdk)) == canonical(previous)
    old['previous'](PRIOR['BUILD']['SPLIT']['BASE'], sdk)


def main():
    work = Path(sys.argv[1]) if len(sys.argv) == 3 else None
    sdk = json.loads(Path(sys.argv[2]).read_bytes()) if work else None
    cases = BUILD['cases']()
    evidence = {} if sdk else json.loads(gzip.decompress(DATA.read_bytes()))
    video = PRIOR['BUILD']['SPLIT']['BUILD']['VIDEO']
    program = canonical(runpy.run_path(str(video/'cases.py'))['cases']()['program'])
    for side, d in [('old', BASE), ('new', HERE)]:
        proof = json.loads((d/'readback.json').read_bytes())
        pin = proof['final_archive_sha256']
        if sdk:
            assert sha256((work/(side+'.tar.gz')).read_bytes()).hexdigest() == pin
            root = work/side
            assert {k: sha256((root/k).read_bytes()).hexdigest() for k in proof['files']} == proof['files']
            evidence[side] = dict(archive=pin)
            for runtime, args in [('python', [sys.executable, '-IB', HERE/'probe.py']), ('node', ['node', HERE/'probe.mjs'])]:
                evidence[side][runtime] = subprocess.check_output([*args, root], input=program, timeout=30).decode().strip()
        assert evidence[side]['archive'] == pin
        assert evidence[side]['python'] == evidence[side]['node'] == ('read' if side == 'new' else 'missing id')
    if sdk:
        evidence['records'] = collect(cases, sdk)
    check(cases, evidence['records'])
    verify_existing(sdk)
    if sdk:
        DATA.write_bytes(gzip.compress(canonical(evidence), mtime=0))


if __name__ == '__main__':
    main()
