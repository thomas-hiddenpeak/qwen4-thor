"""Check the two public readers on frozen native and controlled SDK responses."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / 'serve-structured-dispatch-20261220'
PRIOR = HERE.parent / 'serve-response-resume-input-20261220'
STOCK = runpy.run_path(str(BASE / 'cases.py'))
TAGS = STOCK['BASE']['TAGS']


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def cases(source):
    rows = {}
    for kind in ('function', 'custom'):
        for label, template, allowed in (
                ('decline', 'refusal', False), ('decline-first', 'refusal', False),
                ('decline-null', 'refusal', False), ('root', 'refusal', False),
                ('comment-decline', 'refusal', False), ('structured-comment', 'refusal', False),
                ('first-async', 'refusal', False), ('final', 'answer', False),
                ('final-first', 'reversed', False), ('async-after-final', 'async-last', False),
                ('async-decline', 'refusal', True), ('child-decline', 'refusal', True),
                ('async-final', 'async', True), ('preamble', 'implicit', True),
                ('preamble-first', 'implicit', True), ('comment', 'update', True)):
            src = source[kind+'/'+template+'/stream']
            body = deepcopy(src['body'])
            flow = [json.loads(s[6:]) for s in src['wire'].splitlines() if s.startswith('data: {')]
            reply = flow[-1]['response']
            structured = label == 'structured-comment'
            if not structured:
                # Cover both an absent format and an explicit plain format.
                for obj in [body, *(e['response'] for e in flow if 'response' in e)]:
                    if kind == 'function':
                        del obj['text']
                    else:
                        obj['text'] = dict(format=dict(type='text'))
            if label in ('first-async', 'async-decline'):
                body['tools'][0]['async'] = True
                for e in (flow[2], flow[5]):
                    e['item']['async'] = True
            if template == 'refusal':
                for event in flow[6:-1]:
                    if label in ('root', 'child-decline'):
                        event['agent'] = dict(agent_name='root' if label == 'root' else 'root/reader')
                    if 'item' in event:
                        item = event['item']
                        if 'agent' in event:
                            item['agent'] = event['agent']
                        if label in ('decline', 'async-decline', 'first-async'):
                            del item['phase']
                        elif label == 'decline-null':
                            item['phase'] = None
                        elif label in ('comment-decline', 'structured-comment'):
                            item['phase'] = 'commentary'
            if label in ('decline-first', 'first-async', 'preamble-first'):
                for e in flow[2:-1]:
                    e['output_index'] = 1 - e['output_index']
                flow[2:-1] = flow[6:-1] + flow[2:6]
            reply['output'] = [e['item'] for e in flow if e['type'] == 'response.output_item.done']
            assert len(reply['output']) == 2
            for mode in ('get', 'stream', 'numeric', 'lookup', 'key-json', 'key-stream'):
                cut = len(flow)-2 if mode == 'numeric' else 0
                wire = STOCK['BASE']['wire'](flow[cut:-1] if mode == 'lookup' else flow[cut:], cut)
                for beta in (False, True):
                    # The reused probes use /native/ to select the plain call assertion.
                    key = '/'.join((kind, 'structured' if structured else 'native', label, mode))
                    rows[key + ('-beta' if beta else '')] = dict(
                        body=dict(body, stream=False) if mode == 'key-json' else body,
                        rid=reply['id'], saved=json.dumps(reply), mode=mode, beta=beta,
                        after=cut-1 if cut else None, wire=wire, last=len(flow)-1, calls=src['calls'],
                        before='tool' if structured else 'plain', expected='plain' if allowed else 'rejected')
        for label in ('absent', 'null', 'no-type', 'part-no-type', 'marker'):
            sample = rows[kind+'/native/decline/stream']
            flow = [json.loads(s[6:]) for s in sample['wire'].splitlines() if s.startswith('data: {')]
            call, note = flow[-1]['response']['output']
            if label == 'null':
                note['phase'] = None
            elif label == 'no-type':
                del note['type']
            elif label == 'part-no-type':
                del note['content'][0]['type']
            elif label == 'marker':
                note = dict(type='message')
            flow = [*flow[:6], flow[-1]]
            flow[-1]['response']['output'] = [call]
            del flow[1]['response']['object']
            flow[1]['response']['output'] = [note]
            for mode in ('stream', 'lookup', 'key-stream'):
                wire = STOCK['BASE']['wire'](flow[:-1] if mode == 'lookup' else flow, 0)
                for beta in (False, True):
                    key = '/'.join((kind, 'native', 'progress', label, mode))
                    rows[key + ('-beta' if beta else '')] = dict(
                        sample, saved=json.dumps(flow[-1]['response']), mode=mode, beta=beta,
                        wire=wire, last=6, expected='plain' if label == 'marker' else 'rejected')
    return rows


def collect(work, sdk, rows, previous, pins):
    fixtures = dict(paired=json.dumps(rows), previous=json.dumps(previous))

    def run(spec):
        group, tag = spec
        side = 'old' if group == 'old' else 'new'
        root = work / side
        cmd = ([sdk[tag], '-IB', BASE/'read.py', root] if tag.startswith('python-') else
               ['node', BASE/'read.mjs', root, sdk[tag]])
        process = subprocess.run(cmd, text=True, capture_output=True, timeout=90,
                                 input=fixtures['previous' if group == 'previous' else 'paired'])
        if process.returncode:
            raise RuntimeError(f'{tag} {group} {process.stderr[:1500]}')
        result = json.loads(process.stdout)
        assert result.pop('tag') == tag
        return group, tag, result

    for side, receipt in pins.items():
        assert sha256((work/(side+'.tar.gz')).read_bytes()).hexdigest() == receipt['final_archive_sha256']
        for path, pin in receipt['files'].items():
            assert sha256((work/side/path).read_bytes()).hexdigest() == pin
    values = dict(old={}, new={}, previous={})
    with ThreadPoolExecutor(3) as workers:
        for group, tag, result in workers.map(run, [(k, t) for k in values for t in TAGS]):
            values[group][tag] = result
            print(group, tag, flush=True)
    path = work/'observations.json.gz'
    path.write_bytes(gzip.compress(json.dumps(values, separators=(',', ':')).encode(), mtime=0))
    return path


def main():
    assert __debug__
    pins = dict(old=read(PRIOR/'readback.json'), new=read(HERE/'readback.json'))
    assert pins['old']['final_archive_sha256'] == pins['new']['previous_archive_sha256']
    old, new = (v['files'] for v in pins.values())
    assert set(old) == set(new) and len(old) == 8
    assert sorted(p for p in old if old[p] != new[p]) == pins['new']['changed'] == [
        'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    previous = STOCK['cases']()
    rows = cases(previous)
    assert len(previous) == 640 and len(rows) == 444
    path = HERE/'observations.json.gz'
    if len(sys.argv) > 1:
        work, sdk = map(Path, sys.argv[1:])
        path = collect(work, read(sdk), rows, previous, pins)
    observations = read(path)
    assert observations['previous'] == read(BASE/'observations.json.gz')['new']
    first = read(HERE/'progress-first.json.gz')
    assert first['old'] == observations['old'] and first['previous'] == observations['previous']
    query = read(HERE/'query.json')['results']
    assert len(query['new']) == len(query['old']) == 3
    assert all(row['failed'] for row in query['old'].values())
    assert all(not row['failed'] for row in query['new'].values())
    assert len(query['mixed_first']) == len(query['mixed_final']) == 2
    assert all(row['reads'] == 1 for row in query['mixed_first'].values())
    assert all(row['reads'] == 0 and not row['operations'] for row in query['mixed_final'].values())
    changes = 0
    for side, field in [('old', 'before'), ('new', 'expected')]:
        counts = Counter()
        assert set(observations[side]) == set(TAGS)
        for tag, runs in observations[side].items():
            assert set(runs) == ({'node'} if tag.startswith('node-') else {'sync', 'asynchronous'})
            for api, results in runs.items():
                assert results.keys() == rows.keys()
                for name, row in rows.items():
                    mode, state = row['mode'], row[field]
                    reads = [True, False] if mode == 'lookup' else [mode not in ('get', 'key-json')]
                    done = mode in ('stream', 'numeric') and state != 'rejected'
                    pos = 1 if mode in ('stream', 'lookup') else row['after']
                    if '/progress/' in name and state == 'rejected':
                        reads, pos = [True], None if mode == 'key-stream' else 0
                    expected = [reads, state, done, row['last'] if done else pos]
                    assert results[name] == expected, (side, tag, api, name, results[name], expected)
                    if side == 'new':
                        failed = tag.startswith('python-') and '/part-no-type/' in name
                        prior = observations['old'][tag][api][name] if failed else expected
                        assert first['new'][tag][api][name] == prior
                        changes += failed
                    counts[state] += 1
        assert counts == (dict(plain=4200, tool=240) if side == 'old' else dict(plain=1560, rejected=2880))
    assert changes == 96
    print('4440 paired SDK probes, 2880 conflicting dispatches stopped, 1560 allowed, 6400 unchanged.')


if __name__ == '__main__':
    main()
