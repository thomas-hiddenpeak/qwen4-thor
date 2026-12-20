"""Replay ID-only and locally checked message lookups on the exact archives."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import gzip
import json
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
CASES = runpy.run_path(str(HERE/'cases.py'))
BASE = CASES['BASE']
PREVIOUS = runpy.run_path(str(BASE/'verify.py'))
TAGS = PREVIOUS['TAGS']
MODES = ('old', 'new', 'new-retained')


def receipts():
    a,b = (json.loads((stage/'readback.json').read_bytes()) for stage in (BASE,HERE))
    assert b['previous_archive_sha256'] == a['final_archive_sha256'] != b['final_archive_sha256']
    assert len(b['files']) == 8 and a['files'].keys() == b['files'].keys()
    changed = sorted(p for p, digest in b['files'].items() if a['files'][p] != digest)
    assert changed == b['changed'] == ['tools/serve_responses/stream_client.' + e for e in ('d.mts','mjs','py')]
    return dict(old=a, new=b)


def collect(sdk, directory, cases):
    pins = receipts()
    for name, receipt in pins.items():
        root = directory/name
        assert sha256((directory/(name+'.tar.gz')).read_bytes()).hexdigest() == receipt['final_archive_sha256']
        for path, digest in receipt['files'].items():
            assert sha256((root/path).read_bytes()).hexdigest() == digest
    payload = json.dumps(cases).encode()

    def observe(tag):
        results = {}
        for mode in MODES:
            root = directory/mode.split('-')[0]
            flag = 'bound' if mode == 'new-retained' else 'unbound'
            command = ([sdk[tag], '-IBWignore', HERE/'targets.py', root, flag] if tag.startswith('python-')
                       else ['node', HERE/'targets.mjs', root, sdk[tag], flag])
            data = json.loads(subprocess.check_output(command, input=payload, timeout=80))
            assert list(data) == [tag]
            results[mode] = data[tag]
        return tag, results

    with ThreadPoolExecutor(max_workers=3) as pool:
        observations = dict(pool.map(observe, TAGS))
    # The previous explicit message, media, reference and phase corpus must
    # remain unchanged when callers do not attach the optional snapshot.
    prior = runpy.run_path(str(BASE/'cases.py'))['fixtures']()
    checked = PREVIOUS['collect'](directory, sdk, prior, {'new':pins['new']})
    assert checked['new'] == json.loads(gzip.decompress((BASE/'observed.json.gz').read_bytes()))['new']
    print('Previous 3510 results retained without originals')
    return observations


def verify(data, cases):
    rows = cases['rows']
    assert len(rows) == 187 and set(data) == set(TAGS)
    stats = Counter((row['posts'],row['visible'],row['valid']) for row in rows)
    assert stats == {(1,False,True):49, (1,True,False):38, (1,False,False):52,
                     (1,True,True):36, (0,True,False):12}
    for tag in TAGS:
        assert set(data[tag]) == set(MODES)
        assert data[tag]['new'] == data[tag]['old']
        clients = ('sync', 'async') if tag.startswith('python-') else ('async',)
        for mode in MODES:
            bound = mode == 'new-retained'
            expected = [[client, row['name'], row['valid' if bound else 'visible'], row['posts']]
                        for client in clients for row in rows if bound or row['posts']]
            for result, wanted in zip(data[tag][mode], expected, strict=True):
                assert result == wanted and type(result[2]) is bool and type(result[3]) is int, (tag,mode,result,wanted)
    print('1870 retained message checks, 490 recovered, 380 extra conflicts, 120 rejected locally')
    print('1750 ID-only pairs unchanged, including 490 rejections and 380 undetectable conflicts')


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument('--sdk', type=Path)
    cli.add_argument('--work', type=Path)
    cli.add_argument('--output', type=Path)
    opts = cli.parse_args()
    if bool(opts.sdk) != bool(opts.work) or (opts.output and not opts.work):
        cli.error('Supply --sdk and --work to replay')
    cases = CASES['fixtures']()
    receipts()
    archived = HERE/'observed.json.gz'
    if opts.sdk:
        data = collect(json.loads(opts.sdk.read_bytes()), opts.work.resolve(), cases)
        verify(data, cases)
        if opts.output:
            with opts.output.open('xb') as out:
                out.write(gzip.compress(json.dumps(data, separators=(',',':')).encode(), mtime=0))
        else:
            assert data == json.loads(gzip.decompress(archived.read_bytes()))
    else:
        verify(json.loads(gzip.decompress(archived.read_bytes())), cases)


if __name__ == '__main__':
    main()
