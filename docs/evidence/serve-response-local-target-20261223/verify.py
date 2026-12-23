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
    method = row['method']
    params = {'beta':'true'} if beta else {}
    if method.startswith(('key','unknown')):
        verb, path = 'POST', root
    elif method == 'cancel':
        verb, path = 'POST', root + '/' + row['rid'] + '/cancel'
    else:
        verb, path = 'GET', root + '/' + row['rid']
        if method == 'resume':
            params.update(stream='true', starting_after='1')
    (actual, url), = sent
    parts = urlsplit(url)
    assert (actual, parts.path) == (verb, path) and not (parts.netloc or parts.fragment or parts.scheme)
    assert sorted(parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True)) == sorted(params.items())


def outcome(case, method, row, before):
    if case in ('valid', 'template', 'override'):
        return ['ok', 'resp_d529eb1a20987b000e8c730a33610a6e']
    message = 'Invalid or mismatched original program dispatch'
    if case == 'previous':
        message = 'Response reuses its previous response ID'
        if method == 'cancel':
            message = 'Cancellation targets the previous response'
        elif method == 'unknown' or before and method in ('key', 'get', 'get_stream'):
            message = 'Stored response reuses its previous response ID'
    elif case == 'origin' and method == 'unknown_stream':
        message = 'Reused original program response ID'
    elif case == 'missing':
        message = 'Invalid or mismatched local tool history'
    elif case == 'value':
        message = 'Tool result differs from declaration'
    else:
        assert case in ('origin', 'proof', 'version')
    return [message, row['rid']]


def verify():
    source = HERE.parent / 'serve-followup-program-20261223' / 'source.json.gz'
    assert (HERE/'source.json.gz').read_bytes() == source.read_bytes()
    samples = runpy.run_path(str(HERE/'cases.py'))['cases']()
    expected = {str(b)+'/'+k for b in (0,1) for k in samples}
    assert len(expected) == 144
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
            for key, (now, sent, cursor) in client[mode].items():
                variant, method, case = key.split('/')
                row = samples[method+'/'+case]
                old, paths, position = prior[mode][key]
                assert old == outcome(case, method, row, True)
                assert now == outcome(case, method, row, False)
                valid = now[0] == 'ok'
                expected_cursor = ([5, True] if valid else [1, False]) if method == 'resume' else None
                assert cursor == position == expected_cursor
                if paths:
                    route(paths, row, variant == '1')
                unknown = method.startswith('unknown') and case in ('previous','origin')
                if valid or unknown:
                    assert len(sent) == 1 and sent == paths and old == now
                    counts['valid' if valid else 'deferred'] += 1
                else:
                    early = method in ('cancel','key_stream','resume') or case == 'missing'
                    assert len(paths) == (0 if early else 1) and sent == []
                    counts['already_local' if early else 'prevented'] += 1
    assert counts == dict(valid=480, deferred=80, already_local=460, prevented=420)
    print('1440 SDK outcomes', dict(counts))


def replay(path, sdk, row):
    sys.path.insert(0,str(ROOT))
    from tools.ci import client_handoff as clients
    with tempfile.TemporaryDirectory() as scratch, open(path,'rb') as stream:
        clients.verify_archive(stream, row['final_archive_sha256'], row['files'])
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode='r:gz') as package:
            package.extractall(scratch, filter='data')
        actual = DRIVER['collect'](Path(scratch), json.loads(Path(sdk).read_bytes()))
        assert actual == load('after')
    print(len(row['files']), 'files matched 1440 isolated SDK outcomes')


if __name__ == '__main__':
    assert not sys.flags.optimize
    verify()
