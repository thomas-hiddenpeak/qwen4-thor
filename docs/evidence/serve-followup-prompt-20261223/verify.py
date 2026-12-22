"""Check every request from stream position through the last input page."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import gzip
import json
from pathlib import Path
import subprocess
import sys
from urllib.parse import parse_qsl, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from cases import cases, simple, samples as original_samples

VERSIONS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
DATA = HERE / 'observed.json.gz'


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def collect(root, sdk, samples):
    payload = canonical(samples)

    def run(name):
        command = ([sdk[name], '-IB', HERE / 'client.py', root] if name.startswith('python-') else
                   ['node', HERE / 'client.mjs', root, sdk[name]])
        return json.loads(subprocess.check_output(command, input=payload, cwd=root, timeout=150))

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = dict(zip(VERSIONS, pool.map(run, VERSIONS), strict=True))
    return dict(samples=sha256(payload).hexdigest(), results=results)


def check(samples, observed):
    assert len(samples) == 78
    assert sha256(canonical(samples)).hexdigest() == observed['samples']
    assert samples['video/control']['expected'] == dict(rev=794, start='red', end='blue')
    doc = samples['doc/control']
    title = doc['record']['source']['text'].splitlines()[0].removeprefix('1: # ')
    assert title and doc['expected'] == dict(title=title, citation='[docs/MODEL.md:L1-L3]')
    assert set(observed['results']) == set(VERSIONS)
    counts = Counter()
    for name, result in observed['results'].items():
        assert result['version'] == name.split('-')[1]
        modes = ['node'] if name.startswith('node') else ['sync', 'async_']
        assert set(result) == {'version', *modes}
        for mode in modes:
            logs = result[mode]
            assert len(logs) == 4 * len(samples)
            for label, sample in samples.items():
                for flags in ('00', '01', '10', '11'):
                    value, received, sent = logs[flags + '/' + label]
                    verdict = sample['outcome']
                    assert received is (verdict == 'ok'), (name, mode, label, flags, value)
                    assert canonical(value) == canonical(sample['expected'] if received else verdict)
                    counts[verdict] += 1
                    length = sample['calls']
                    assert len(sent) == length, (name, mode, label, sent)
                    rid = sample['rid']
                    for index, (method, url, header) in enumerate(sent):
                        i = index
                        assert header == ('responses_multi_agent=v1' if flags[1] == '1' else None)
                        uri = urlsplit(url)
                        query = {'beta':'true'} if flags[0] == '1' else {}
                        path = '/v1/responses/' + rid
                        marked = not i and sample['mode'] == 'key'
                        if marked:
                            path = '/v1/responses'
                        elif i:
                            path += '/input_items'
                            query.update(order='asc', limit=str(sample['limit']))
                            if i > 1:
                                query['after'] = sample['pages'][i-2]['last_id']
                        elif sample['mode'] == 'resume':
                            query.update(stream='true', starting_after=str(sample['after']))
                        assert method == ('POST' if marked else 'GET')
                        assert not (uri.scheme or uri.netloc or uri.fragment) and path == uri.path
                        assert sorted(parse_qsl(uri.query, keep_blank_values=True)) == sorted(query.items())
                        counts[method] += 1
    return dict(counts)


def check_baseline():
    old = json.loads(gzip.decompress((HERE / 'old.json.gz').read_bytes()))
    inputs = dict(simple(original_samples()))
    assert len(inputs) == 16 and sha256(canonical(inputs)).hexdigest() == old['samples']
    assert set(old['results']) == set(VERSIONS)
    counts = Counter()
    for name, result in old['results'].items():
        assert result['version'] == name.split('-')[1]
        modes = ['node'] if name.startswith('node') else ['sync', 'async_']
        assert set(result) == {'version', *modes}
        for mode in modes:
            logs = result[mode]
            assert len(logs) == 64
            for label, sample in inputs.items():
                rule = label.split('/')[-1]
                refused = rule in ('conflict', 'inherited') or label == 'doc/parent'
                for flags in ('00', '01', '10', '11'):
                    value, received, sent = logs[flags + '/' + label]
                    assert received is not refused
                    assert canonical(value) == canonical('invalid' if refused else sample['expected'])
                    assert all(method == 'GET' for method, _, _ in sent)
                    if rule == 'changed':
                        counts['unbound_version'] += 1
                    elif refused and rule != 'conflict':
                        counts['valid_rejected'] += 1
                    else:
                        counts['controls'] += 1
    assert counts == dict(unbound_version=80, valid_rejected=120, controls=440)
    print('before: 640 operations', dict(counts))


def verify():
    check_baseline()
    samples = cases()
    observed = json.loads(gzip.decompress(DATA.read_bytes()))
    stats = check(samples, observed)
    assert stats == dict(ok=960, invalid=2160, GET=8480, POST=680)
    print('six SDKs', stats)
    return samples, observed


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Use assertions')
    samples, observed = verify()
    if len(sys.argv) == 2:
        assert collect(ROOT, json.loads(Path(sys.argv[1]).read_bytes()), samples) == observed
        print('checkout matched all recorded operations')
    elif len(sys.argv) != 1:
        raise SystemExit('Optionally supply the SDK path table under the project lease')
