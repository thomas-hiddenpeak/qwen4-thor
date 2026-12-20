"""Frozen L1 observations. The optional collector uses only a local CPU probe and mock transports."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PROOF = HERE.parent
TAGS = ('python', 'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
        'node-6.34.0', 'node-7.47.0')


def frozen(stage, name):
    with gzip.open(PROOF / stage / (name + '.json.gz')) as stream:
        return json.load(stream)


def fixtures():
    # Keep the actual returned tool call. Pages are controlled projections of
    # the corresponding *valid* null requests, never records of invalid writes.
    source = frozen('serve-chat-mixed-history-20261212', 'http')[0]
    cid = json.loads(source['body'])['id']
    rows = {}

    def pair(label, middle, index, valid):
        stored = [dict(role='user', content='before'), *middle, dict(role='user', content='next')]
        stored[index+1]['content'] = None
        data = []
        for i, message in enumerate(stored):
            key = 'chatmsg_' + sha256(f'{cid}:{i}'.encode()).hexdigest()
            data.append(dict(message, id=key, name=message.get('name'), content_parts=None))
        page = dict(object='list', has_more=False, data=data, first_id=data[0]['id'], last_id=data[-1]['id'])
        for omit in (True, False):
            request = dict(source['request'], messages=deepcopy(stored), store=True)
            if omit:
                del request['messages'][index+1]['content']
            original = deepcopy(stored)
            for msg in original:
                if msg.get('tool_calls') is None or msg.get('function_call'):
                    msg.pop('tool_calls', None)
            rows[label + ('-missing' if omit else '-null')] = dict(
                id=cid, tag='a'*32, request=request, stored=original,
                wire=[source['body'], json.dumps(page)], valid=not omit or valid,
                audio=label == 'audio')

    for name, fields in [
        ('plain', {}), ('reasoning', dict(reasoning='R')),
        ('reasoning-content', dict(reasoning_content='R')), ('null-refusal', dict(refusal=None)),
        ('null-audio', dict(audio=None)), ('null-tools', dict(tool_calls=None)),
        ('empty-tools', dict(tool_calls=[])), ('null-legacy', dict(function_call=None)),
        ('combined', dict(tool_calls=[], function_call=None, audio=None, refusal=None, reasoning='R')),
    ]:
        pair(name, [dict(role='assistant', **fields)], 0, False)
    for name, fields in [('empty-refusal', dict(refusal='')), ('declined', dict(refusal='no')),
                         ('audio', dict(audio=dict(id='audio_r')))]:
        pair(name, [dict(role='assistant', **fields)], 0, True)
    fn = dict(name='lookup', arguments='{}')
    result = dict(role='function', name='lookup', content=None)
    pair('legacy-result', [dict(role='assistant', function_call=fn, content=None), result], 1, False)
    pair('legacy', [dict(role='assistant', function_call=fn), result], 0, True)
    pair('legacy-empty', [dict(role='assistant', function_call=fn, tool_calls=[]), result], 0, True)
    for name, call in [('function', dict(id='k', type='function', function=fn)),
                       ('custom', dict(id='k', type='custom', custom=dict(name='note', input=''))),
                       ('nested', dict(function=fn)), ('flat', fn)]:
        tool = dict(role='tool', content='ok')
        if 'id' in call:
            tool['tool_call_id'] = call['id']
        pair(name, [dict(role='assistant', tool_calls=[call]), tool], 0, True)
    return rows


def native(probe, rows):
    prior = frozen('serve-nested-presence-review-20261217', 'observations')['rows']
    requests = [r['raw'] for r in prior] + [json.dumps(row['request']) for row in rows.values()]
    batch = ''.join(json.dumps(dict(kind=kind, raw=body, report_plan=i >= len(prior))) + '\n'
                    for i, raw in enumerate(requests) for kind, body in
                    [('chat', raw), ('preflight', '{"request":' + raw + '}')])
    result = subprocess.run([probe], input=batch, text=True, capture_output=True, timeout=30, check=True)
    assert not result.stderr
    replies = list(map(json.loads, result.stdout.splitlines()))
    assert len(replies) == 2 * len(requests) and replies[::2] == replies[1::2]
    assert replies[:2*len(prior):2] == [r['native'] for r in prior]
    return dict(binary=sha256(probe.read_bytes()).hexdigest(), unchanged=len(prior),
                cases=dict(zip(rows, replies[2*len(prior)::2], strict=True)))


def observe(work, paths, schema):
    rows = fixtures()
    result = dict(native=native(work/'native/contract_probe', rows))
    site = subprocess.check_output([schema, '-IB', '-c',
        'import sysconfig;print(sysconfig.get_path("purelib"))'], text=True).strip()
    payload = json.dumps(rows).encode()
    for side, manifest in [('old', PROOF/'serve-implicit-targets-20261220/readback.json'),
                           ('new', HERE/'readback.json')]:
        info = json.loads(manifest.read_bytes())
        assert sha256((work/(side+'.tar.gz')).read_bytes()).hexdigest() == info['final_archive_sha256']
        root = work/side
        for rel, digest in info['files'].items():
            assert sha256((root/rel).read_bytes()).hexdigest() == digest

        def run(tag):
            if tag.startswith('node-'):
                cmd = ['node', HERE/'read.mjs', root, paths[tag]]
            else:
                cmd = [sys.executable if tag == 'python' else paths[tag], '-IB', HERE/'read.py', root]
                if tag != 'python':
                    cmd.append(site)
            data = json.loads(subprocess.check_output(cmd, input=payload, timeout=90))
            assert list(data) == [tag]
            return tag, data[tag]

        with ThreadPoolExecutor(3) as pool:
            result[side] = dict(pool.map(run, TAGS))
    return result


def verify(record):
    rows = fixtures()
    assert len(rows) == 38 and sum(r['valid'] for r in rows.values()) == 28
    assert record['native']['unchanged'] == 826
    assert set(record['native']['cases']) == set(rows)
    for key, row in rows.items():
        result = record['native']['cases'][key]
        assert ('plan' in result) == row['valid'], (key, result)
        assert result['accepted'] == (row['valid'] and not row['audio']), (key, result)
        if not row['valid']:
            assert result['response']['error']['param'].endswith('.content'), (key, result)
        if row['audio']:
            assert result['response']['error']['message'] == 'Audio history must be resolved before rendering'
    for side in ('old', 'new'):
        assert set(record[side]) == set(TAGS)
        for tag, data in record[side].items():
            modes = {'standalone'} if tag == 'python' else {'async'} if tag.startswith('node') else {'sync', 'async'}
            assert set(data) == modes
            for mode, cases in data.items():
                assert set(cases) == set(rows)
                for name, row in rows.items():
                    expected = ([2, 'read_release'] if side == 'old' or row['valid'] else
                                [0, 'missing stored Chat input content'])
                    assert cases[name] == expected, (side, tag, mode, name, cases[name])
    print('Stored Chat presence: 826 unchanged, 38 paired native cases, 418 reader pairs, 110 blocked, 308 accepted')


def check_frozen(data):
    build = json.loads((HERE/'probe.json').read_bytes())
    assert build['result']['passed'] and data['native']['binary'] == build['result']['binary_sha256']
    assert set(build['sources']) == {s for s in build['argv'] if s.endswith('.cpp')}
    for rel, digest in (build['sources'] | build['headers']).items():
        assert sha256((HERE.parents[2]/rel).read_bytes()).hexdigest() == digest
    old = json.loads((PROOF/'serve-implicit-targets-20261220/readback.json').read_bytes())
    new = json.loads((HERE/'readback.json').read_bytes())
    assert old['final_archive_sha256'] == new['previous_archive_sha256'] != new['final_archive_sha256']
    assert old['files'].keys() == new['files'].keys() and len(new['files']) == 8
    assert sorted(k for k in old['files'] if old['files'][k] != new['files'][k]) == new['changed'] == [
        'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs']
    runs = frozen(HERE.name, 'regressions')
    assert runs['standalone'] == frozen('serve-stored-turn-inputs-20261217', 'results')['after']
    assert runs['sdk'] == frozen('serve-sdk-stored-turn-20261217', 'results')
    assert sum(len(rows) for rows in runs['standalone'].values()) == 54
    assert sum(len(rows) for modes in runs['sdk'].values() for rows in modes.values()) == 272


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run without optimization')
    if len(sys.argv) == 4:
        work = Path(sys.argv[1]).resolve()
        data = observe(work, json.loads(Path(sys.argv[2]).read_bytes()), sys.argv[3])
        (work/'observations.json.gz').write_bytes(gzip.compress(json.dumps(data).encode(), mtime=0))
    else:
        assert len(sys.argv) == 1
        data = frozen(HERE.name, 'observations')
        check_frozen(data)
    verify(data)
