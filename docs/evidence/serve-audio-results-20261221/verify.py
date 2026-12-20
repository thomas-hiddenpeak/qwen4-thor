"""Verify the wire observations. Use --sdk to rerun without a network."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[2]/'tools/serve_responses'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
cases = runpy.run_path(str(HERE/'cases.py'))['cases']
CASES = {tag:cases(tag) for tag in TAGS}


def identities(folder):
    return {name: sha256((folder/name).read_bytes()).hexdigest()
            for name in ('write_client.py', 'write_client.mjs', 'write_client.d.mts')}


def collect(sdk):
    def run(tag):
        cmd = ([sdk[tag], '-IB', HERE/'probe.py', SOURCE] if tag.startswith('python-')
               else ['node', HERE/'probe.mjs', SOURCE, sdk[tag]])
        return json.loads(subprocess.check_output(cmd, input=json.dumps(CASES[tag]).encode(), timeout=60))

    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(TAGS, pool.map(run, TAGS), strict=True))


def verify(data):
    assert set(data) == set(TAGS)
    with (HERE.parent/'serve-conversation-pages-20261220/sdk.csv').open() as table:
        sdk = {(r['sdk'], r['target']) for r in csv.DictReader(table)
               if r['method'] == 'POST' and r['single_attempt_only'] == 'yes'}
    paths = {(tag, '/v1/audio/'+key) for tag in TAGS for key in ('speech','transcriptions','translations')}
    assert len(paths) == 18 and paths <= sdk
    before = json.loads((HERE/'before.json').read_bytes())
    assert before['translation_206_read'] and before['speech_truncated_tail_decoded'] == 115244
    assert before['speech_wrong_event_decoded'] == 115244
    assert 'transcript.text.done' not in before['transcription_incomplete_stream_returned']
    adapters = json.loads((HERE/'readers.json').read_bytes())
    assert set(adapters) == set(TAGS)
    capture = runpy.run_path(str(HERE/'cases.py'))['capture']
    asr, translation = '/v1/audio/transcriptions', '/v1/audio/translations'
    for tag in TAGS:
        chain = [v['path'] for v in capture(tag)[0]['sdk_result']['requests'][:4]]
        expected = dict(session=(chain,'ok'), cut=(chain[:3],'Incomplete audio event'),
                        mismatch=(chain[:3],'Audio event mismatch'), asr=([asr]*2,'ok'),
                        lost=([asr]*2,'Missing audio terminal'),
                        **{'partial-asr':([asr],'Unexpected status response')},
                        translation=([translation],'ok'), partial=([translation],'Unexpected status response'))
        assert adapters[tag] == {k:dict(paths=v[0],outcome=v[1]) for k,v in expected.items()}
    print('Checked 48 reader outcomes and follow-up paths')
    first = json.loads((HERE/'first-review.json').read_bytes())
    assert first['head'] == '93c72b38ff14c3d9e8c4efa24cb42cba76e3114b'
    reviews = first['observations']
    assert set(reviews) == set(TAGS)
    fixed, totals = Counter(), Counter()
    for tag, record in data.items():
        language, version = tag.split('-')
        assert record['version'] == version
        for entry in (['sync', 'async_'] if language == 'python' else ['node']):
            actual, seen = record[entry], set()
            for auth in (['key'] if version == '2.8.1' else ['key', 'workload']):
                for row in CASES[tag]['rows']:
                    name = auth+'/'+row['name']
                    seen.add(name)
                    trace = [['POST', '/gateway/v1/audio/'+row['route'], [], '0', None]]
                    want = dict(trace=trace, outcome=row['want'])
                    assert actual[name] == want, (tag, entry, name, actual[name], want)
                    totals[row['want']] += 1
                    if '/review-' in name:
                        old = reviews[tag][entry].pop(name)
                        expected = 'reject' if language == 'python' and name.endswith('review-fraction') else 'accepted'
                        assert old == expected
                        fixed[old,row['want']] += 1
            assert seen == set(actual) and not reviews[tag][entry]
    assert fixed == {('accepted','reject'):184, ('reject','reject'):14, ('accepted','accepted'):144}
    print('First review',dict(fixed))
    assert totals == dict(accepted=450, reject=1008, lost=54, **{'307':54, '401':54, '429':54, '503':54})
    print(len(paths), 'SDK routes,', totals.total(), 'observations', dict(totals))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.output and not args.sdk:
        parser.error('Provide --sdk to run the in-memory probes')
    target = HERE/'observed.json.gz'
    previous = json.loads((HERE.parent/'serve-completions-result-20261221/helpers.json').read_bytes())
    hashes = dict(previous=previous['current'], current=identities(SOURCE))
    assert hashes == json.loads((HERE/'helpers.json').read_bytes())
    if args.sdk:
        data = collect(json.loads(args.sdk.read_bytes()))
        if args.output:
            with args.output.open('xb') as out:
                out.write(gzip.compress(json.dumps(data, separators=(',', ':')).encode(), mtime=0))
        verify(data)
        if not args.output:
            assert data == json.load(gzip.open(target))
    else:
        verify(json.load(gzip.open(target)))
