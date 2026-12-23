"""Verify every selector, request and receipt without network or model access."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys
import tarfile
import tempfile
from urllib.parse import parse_qsl, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DRIVER = runpy.run_path(str(HERE / 'collect.py'))


def load(name):
    return json.loads(gzip.decompress((HERE / (name + '.json.gz')).read_bytes()))


def route(sent, row, beta):
    root = '/v1/responses'
    target = root + '/' + row['rid']
    if row['mode'] == 'key':
        first = ('POST', root, {})
    else:
        params = {'stream':'true','starting_after':'1'} if row['mode'] == 'resume' else {}
        first = ('GET', target, params)
    expected = [first, ('GET', target+'/input_items', {'order':'asc','limit':'3'}),
                ('GET', target+'/input_items', {'order':'asc','limit':'3','after':row['pages'][0]['last_id']})]
    for (method, url), (verb, path, params) in zip(sent, expected):
        if beta:
            params['beta'] = 'true'
        parts = urlsplit(url)
        assert (method, parts.path) == (verb, path) and not (parts.netloc or parts.fragment or parts.scheme)
        assert sorted(parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True)) == sorted(params.items())


def verify():
    samples = runpy.run_path(str(HERE/'cases.py'))['cases']()
    expected = {str(b)+'/'+k for b in (0,1) for k in samples}
    assert len(expected) == 90
    before, after = load('before'), load('after')
    payload = json.dumps(samples, sort_keys=True, separators=(',', ':')).encode()
    assert before['samples'] == after['samples'] == sha256(payload).hexdigest()
    counts = Counter()
    assert set(before['results']) == set(after['results']) == set(DRIVER['VERSIONS'])
    for version, client in after['results'].items():
        prior = before['results'][version]
        assert client['version'] == prior['version'] == version.split('-')[1]
        modes = {'sync','async_'} if version.startswith('python') else {'node'}
        assert set(client) == set(prior) == modes | {'version'}
        for mode in modes:
            assert set(client[mode]) == set(prior[mode]) == expected
            for key, (now, sent) in client[mode].items():
                variant, name = key.split('/',1)
                case = name.split('/')[-1]
                old, paths = prior[mode][key]
                assert len(paths) == 3
                route(paths, samples[name], variant == '1')
                previous = dict(name='another_function', page='Invalid saved tool submission targets')
                assert old == previous.get(case, 'read_release')
                if case in ('ok','page'):
                    assert [now, sent] == [old, paths]
                else:
                    assert case in ('arguments','name','async') and sent == paths[:1]
                    assert now == ('Function arguments differ from declaration' if case == 'arguments'
                                   else 'Missing original program declaration')
                counts[case] += 1
    assert counts == {k:180 for k in ('ok','page','name','arguments','async')}
    print('900 SDK outcomes', dict(counts))


def replay(path, sdk, row):
    sys.path.insert(0,str(ROOT))
    from tools.ci import client_handoff as clients
    with tempfile.TemporaryDirectory() as scratch, open(path,'rb') as stream:
        clients.verify_archive(stream, row['final_archive_sha256'], row['files'])
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode='r:gz') as package:
            package.extractall(scratch, filter='data')
        if len(row['files']) == 8:
            samples = runpy.run_path(str(HERE/'cases.py'))['cases']()
            runpy.run_path(str(HERE/'reader.py'))['run'](Path(scratch), samples)
            return
        actual = DRIVER['collect'](Path(scratch), json.loads(Path(sdk).read_bytes()))
        assert actual == load('after')
    print(len(row['files']), 'files matched 900 isolated SDK outcomes')


if __name__ == '__main__':
    assert not sys.flags.optimize
    verify()
