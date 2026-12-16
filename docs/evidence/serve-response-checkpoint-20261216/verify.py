"""Verify the archived cross-process handoff without SDK installations, secrets or hardware."""
import gzip
import hashlib
import hmac
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from replay import samples, PRIOR

SDKS = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}


def read(p):
    raw = p.read_bytes()
    return json.loads(gzip.decompress(raw) if p.suffix == '.gz' else raw)


def expected(signed):
    prefixes, suffixes = samples()
    assert len(prefixes) == 2 and len(suffixes) == 15
    assert {k for k,v in suffixes.items() if v['valid']} == {'resume-same','resume-order','prompt-original'}
    result = {}
    for label, row in suffixes.items():
        end = 8 if label == 'resume-release-direct' else 30 if row['source']=='prompt' else 17
        if not signed or row['valid']:
            result[label] = ['accept', end, 'closed' if signed else 'numeric']
            continue
        reason = 'Request tool settings changed or reader mode changed on resume'
        if label == 'prompt-replaced':
            reason = 'Response prompt differs from request or stream'
        if label == 'resume-text':
            reason = 'Request text settings changed on resume'
        result[label] = ['reject', prefixes[row['source']]['start'], reason]
    return result


def check(data, signed, files):
    assert data['readers'] == {Path(p).name:v for p,v in files.items() if 'stream_client.' in p}
    assert set(data['exports']) == set(data['results']) == SDKS
    sources = samples()[0]
    exports = data['exports']['node-7.47.0']
    assert exports.keys() == sources.keys()
    for kind, (number, token) in exports.items():
        assert number == sources[kind]['start']
        if signed:
            body, tag = token.rsplit('.', 1)
            mac = '\0'.join(('q4t.responses.cursor.v1', '团队/fixture/flow', sources[kind]['id'], body))
            assert hmac.digest(bytes(range(32)), mac.encode(), 'sha256').hex() == tag
            fields = body.split('.')
            assert fields[:4] == ['q4t_rc1', str(number), '0', 'in_progress']
            assert fields[5] == ('1' if kind=='prompt' else '-')
            assert len(fields[6]) == (1 if kind=='prompt' else 64)
        else:
            assert token is None
    decisions = expected(signed)
    for sdk, row in data['results'].items():
        assert row['from_sdk'] in SDKS and sdk.split('-')[0] != row['from_sdk'].split('-')[0]
        assert data['exports'][sdk] == exports
        assert row['decisions'] == decisions


if __name__ == '__main__':
    current = read(HERE/'readback.json')
    prior = read(PRIOR/'readback.json')
    assert current['previous_archive_sha256'] == prior['final_archive_sha256']
    assert current['files'].keys() == prior['files'].keys() and len(current['files']) == 8
    changes = {name for name,v in current['files'].items() if v != prior['files'][name]}
    assert set(current['changed']) == changes == {'tools/serve_responses/stream_client.'+x for x in ('mjs','py','d.mts')}
    logs = read(HERE/'checks.json.gz')
    assert logs['check-01.py.log'].count(' ... ok\n') == 169 and logs['check-01.py.log'].rstrip().endswith('OK')
    assert {'# pass 160','# fail 0','# cancelled 0','# skipped 0'} <= set(logs['check-01.mjs.log'].splitlines())
    assert logs['tsc_exit'] == 0 and not logs['types.log'] and '--strict' in logs['tsc']
    records = read(HERE/'observations.json.gz')
    check(records['numeric'], False, prior['files'])
    check(records['signed'], True, current['files'])
    print('PASS 329 reader tests, TypeScript, 18 valid restores, 72 rejections and 18 closed terminal guards.')
