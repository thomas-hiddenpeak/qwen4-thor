"""Check stored image sources, visual limits and the exact standalone readers offline."""
import gzip
import hashlib
import json
from pathlib import Path
from urllib.parse import parse_qs

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-stored-media-contracts-20261216'
BASE = HERE.parent / 'serve-responses-group-20261215'
CAPTURE = HERE.parent / 'serve-stored-chat-replay-20261216'
READERS = {'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs'}


def read(name, directory=HERE):
    value = (directory / name).read_bytes()
    return json.loads(gzip.decompress(value) if name.endswith('.gz') else value)


def clients():
    proof, prior = read('readback.json'), read('readback.json', PRIOR)
    files = proof['files']
    assert not proof['model_starts'] and not proof['live_tool_requests']
    assert len(files) == 8 and files.keys() == prior['files'].keys()
    assert {k for k in files if files[k] != prior['files'][k]} == READERS
    assert proof['previous_archive_sha256'] == prior['final_archive_sha256'] != proof['final_archive_sha256']
    for path, digest in files.items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == digest
    packages = read('registration/packages.json', BASE)
    for role in ('primary', 'fallback'):
        original = packages[role]
        observed = proof['packages'][role]
        assert original['manifest_sha256'] == observed['manifest_sha256']
        for key in READERS:
            assert observed['client_files'][key] == original['client_files'][key] != files[key]

    return proof


def cpu():
    tests = read('tests.json.gz')
    for key, n in (('py', 111), ('bridge', 16), ('receipts', 23)):
        log = tests['logs'][key]
        assert f'Ran {n} tests' in log and log.rstrip().endswith('OK')
    js = tests['logs']['js']
    assert all('# ' + label in js for label in ('tests 119', 'pass 119', 'fail 0', 'skipped 0'))
    owner = HERE.parent / 'serve-moe-stream-release-20261216'
    build = tests['build']
    assert build['test_sources'] == {'probe.cpp': hashlib.sha256((HERE / 'probe.cpp').read_bytes()).hexdigest()}
    assert build['linked'] == read('unit.json.gz', owner)['build']['linked']
    assert build['changed'] == {k: pair[1] for k, pair in read('native.json', owner)['changed'].items()}


def check_queries(queries, case):
    assert len(queries) == case['requests'] == len(case['pages'])
    for i, query in enumerate(queries):
        args = dict(limit=['100'], order=['asc'])
        if i:
            args['after'] = [case['pages'][i-1]['last_id']]
        assert parse_qs(query) == args


def playback(proof):
    record = read('replay.json.gz')
    native, batch = record['native'], record['batch']
    assert len(native) == proof['cpu_cases'] == 73
    accepted = {k: row['native'] == 'accept' for k, row in native.items()}
    assert sum(accepted.values()) == proof['valid'] == 18
    rejected = {k for k, ok in accepted.items() if not ok}
    assert len(rejected) == proof['rejected'] == 55
    for kind in ('still', 'clip', 'mixed', 'implicit'):
        assert accepted[kind + '-8'] and 'media item limit' in native[kind + '-9']['native']
    assert accepted['independent-8'] and accepted['many-frames'] and accepted['untyped-raw']
    assert len(native['many-frames']['messages'][1]['content'][0]['video_frames']) == 32
    assert accepted['image-0'] and native['frame-0']['native'] == 'reject media_url_unsupported'
    assert accepted['image-28'] and not accepted['frame-28']
    assert accepted['image-13'] and 'credential-free' in native['image-14']['native']
    assert 'credential-free' in native['image-7']['native']
    assert native['image-18']['native'] == 'reject base64'
    assert native['frame-27']['native'] == 'reject media_base64_invalid'
    previous = read('replay.json.gz', PRIOR)
    assert record['regression'] == previous['after']
    assert len(previous['native']) == proof['previous_cases'] == 97
    assert not record['regression']['diff']
    assert set(record['before']['diff']) == rejected and not record['after']['diff']
    for key in ('python', 'node'):
        assert record['before'][key] == dict.fromkeys(native, True)
        assert record['after'][key] == accepted
    for name, row in native.items():
        assert row['native'] == 'accept' or row['native'].startswith('reject ')
        case = batch[name]
        assert case['pages'] == row['pages'] and case['count'] == len(row['messages'])
        assert case['expected'] == (row['messages'] if accepted[name] else None)
    prior = read('clients.json.gz', CAPTURE)['standard']
    assert batch.keys() - native.keys() == {'real', 'visual', 'audio-and-citation'}
    for key in batch.keys() - native.keys():
        assert batch[key]['expected'] == prior[key]['offline'] == prior[key]['online']
    versions = record['sdk']
    assert set(versions) == {'standard', 'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                             'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    assert len(versions) - 1 == proof['sdk_versions'] == 6
    gets = posts = pairs = 0
    for version, observed in versions.items():
        if not version.startswith('python'):
            assert observed['replay'].keys() == batch.keys()
            for key, response in observed['replay'].items():
                check_queries(response['queries'], batch[key])
                assert response['online'] == response['offline'] == batch[key]['expected']
                pairs += 1
        if version == 'standard':
            continue
        assert observed['request'].keys() == batch.keys() - rejected
        for key, call in observed['request'].items():
            check_queries(call['gets'], batch[key])
            assert call['sent']['messages'] == batch[key]['expected']
            posts += 1
            gets += len(call['gets'])
    assert pairs == 228 and gets == proof['simulated_gets'] == 174
    assert posts == proof['simulated_posts'] == 126


if __name__ == '__main__':
    cpu()
    playback(clients())
    print('Stored vision L1. 73 native cases, 97 previous cases, 269 contracts, 228 replay pairs, 126 SDK submissions.')
