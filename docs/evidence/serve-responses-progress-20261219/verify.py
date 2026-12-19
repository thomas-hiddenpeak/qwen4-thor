"""Replay one native project lookup and isolated tool turns with the pinned SDKs."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-chat-tool-name-20261219/readback.json'
QUERY = HERE.parent / 'serve-program-choice-20261216/http.json.gz'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
        'node-6.34.0', 'node-7.47.0')


def tool(kind):
    custom = kind == 'custom'
    field = 'input' if custom else 'arguments'
    tag = 'response.custom_tool_call_input.' if custom else 'response.function_call_arguments.'
    payload = 'STATUS' if custom else '{}'
    body = dict(stream=True, store=True, model='qwen3.8-flash-next', input='lookup',
                tools=[dict(type=kind, name='lookup')], text=dict(format=dict(type='json_object')))
    start = dict(id='resp_878', object='response', model=body['model'], metadata={}, background=False,
                 store=True, status='in_progress', output=[])
    call = dict(type='custom_tool_call' if custom else 'function_call', id='fc_878',
                name='lookup', call_id='call_878', status='completed', **{field: payload})
    base = dict(item_id=call['id'], output_index=0)
    return body, [
        dict(type='response.created', response=start),
        dict(type='response.in_progress', response=start),
        dict(type='response.output_item.added', output_index=0,
             item=dict(call, status='in_progress', **{field: ''})),
        dict(base, type=tag + 'delta', delta=payload),
        dict(base, type=tag + 'done', **{field: payload}),
        dict(type='response.output_item.done', output_index=0, item=call),
        dict(type='response.completed', response=dict(start, status='completed', output=[call]))]


def wire(frames, start):
    return ''.join('event: ' + row['type'] + '\r\ndata: ' +
                   json.dumps(dict(row, sequence_number=i)) + '\r\n\r\n'
                   for i, row in enumerate(frames, start))


def fixtures():
    native = json.loads(gzip.decompress(QUERY.read_bytes()))
    answer = native['answer']
    frames = [json.loads(s.split('data: ')[1]) for s in answer['body'].strip().split('\r\n\r\n')]
    assert [e['sequence_number'] for e in frames] == list(range(18))
    assert frames[-1]['response'] == json.loads(native['saved']['body'])
    assert [row['type'] for row in frames[-1]['response']['output']] == ['program_output', 'message']
    rows = {}
    for kind, (body, events) in [('query', (answer['request'], frames)),
                                 ('function', tool('function')), ('custom', tool('custom'))]:
        response = events[-1]['response']
        output = response['output']
        expected = '{"revision": 792}' if kind == 'query' else ['call_878']
        prefix, full = events[:2], events[2:]

        def add(case, tail, mode='signed', old=expected, new=expected):
            position = len(events) - 2 if mode == 'numeric' else 1
            item = dict(request=body, rid=response['id'], prefix=wire(prefix, 0),
                        raw=json.dumps(response) if mode == 'get' else wire(tail, position + 1),
                        position=position, mode=mode, final=position + len(tail), old=old, new=new)
            rows[kind + '-' + case] = item

        add('complete', full)
        add('get', [], mode='get')
        add('numeric', full[-1:], mode='numeric')
        add('missing-all', full[-1:], mode='live', new=None)
        add('missing-start', full[1:], new=None)
        add('missing-end', full[:-2] + full[-1:], old=None, new=None)
        if kind == 'query':
            add('missing-program', full[2:], new=None)
            add('missing-message', full[:2] + full[-1:], new=None)
            part = dict(output[1]['content'][0], text='{"revision": "792"}')
            altered = dict(response, output=[output[0], dict(output[1], content=[part])])
            if 'output_text' in altered:
                altered['output_text'] = part['text']
            wrong = list(full)
            assert (full[8]['delta'], full[10]['delta']) == ('7', '2')
            wrong[8] = dict(full[8], delta='"7')
            wrong[10] = dict(full[10], delta='2"')
            wrong[-4] = dict(full[-4], text=part['text'])
            wrong[-3] = dict(full[-3], part=part)
            wrong[-2] = dict(full[-2], item=altered['output'][1])
            wrong[-1] = dict(full[-1], response=altered)
            assert ''.join(e['delta'] for e in wrong if e['type'] == 'response.output_text.delta') == part['text']
            add('wrong-type', wrong, old=None, new=None)
        else:
            second = dict(output[0], id='fc_extra', call_id='call_extra')
            extra = dict(response, output=[*output, second])
            add('extra', [*full[:-1], dict(full[-1], response=extra)],
                old=['call_878', 'call_extra'], new=None)
            add('foreign', [full[0], dict(full[1], item_id='other'), *full[2:]], old=None, new=None)
    return rows


def collect(sdk, directory):
    result = {}
    data = json.dumps(fixtures())
    for version in ('old', 'new'):
        root = directory / version
        proof = json.loads((PRIOR if version == 'old' else HERE / 'readback.json').read_bytes())
        assert all(sha256((root / p).read_bytes()).hexdigest() == digest
                   for p, digest in proof['files'].items())
        result[version] = {}
        for tag in TAGS:
            cmd = ([sdk[tag], '-IB', HERE / 'python_sdk.py', root] if tag.startswith('python-')
                   else ['node', HERE / 'node_sdk.mjs', root, sdk[tag]])
            run = subprocess.run(cmd, text=True, input=data, capture_output=True, timeout=60)
            if run.returncode:
                raise RuntimeError(f'{tag} {version}: {run.stderr}')
            row = json.loads(run.stdout)
            assert row.pop('tag') == tag
            result[version][tag] = row
    return result


def verify(result):
    from urllib.parse import parse_qsl, urlsplit

    old = json.loads(PRIOR.read_bytes())
    new = json.loads((HERE / 'readback.json').read_bytes())
    assert new['previous_archive_sha256'] == old['final_archive_sha256']
    assert old['files'].keys() == new['files'].keys()
    assert {p for p in new['files'] if new['files'][p] != old['files'][p]} == set(new['changed']) == {
        'tools/serve_responses/stream_client.py', 'tools/serve_responses/stream_client.mjs'}
    cases = fixtures()
    assert set(result) == {'old', 'new'}
    for version, clients in result.items():
        assert set(clients) == set(TAGS)
        for tag, modes in clients.items():
            assert set(modes) == ({'sync', 'asynchronous'} if tag.startswith('python-') else {'node'})
            for mode, rows in modes.items():
                assert set(rows) == {name + route for name in cases for route in ('/beta', '/ordinary')}
                for key, row in rows.items():
                    name, route = key.split('/')
                    fixture = cases[name]
                    expected = fixture[version]
                    label = version, tag, mode, key
                    assert row['value'] == expected, (label, row)
                    assert (row['error'] is None if expected is not None
                            else isinstance(row['error'], str) and row['error']), label
                    if name.endswith('wrong-type'):
                        assert row['error'] == 'Structured response fields differ from request', label
                    if name.endswith('-extra') and version == 'new':
                        assert row['error'] == 'Missing tool event', label
                    lookup = fixture['mode'] == 'get'
                    assert row['terminal'] is (not lookup and expected is not None), label
                    final = None if lookup else fixture['final'] if expected is not None else fixture['position']
                    assert row['sequence'] == final, label
                    paths = row['sent']
                    assert len(paths) == (2 if fixture['mode'] in ('live', 'signed') else 1), label
                    for i, target in enumerate(paths):
                        url = urlsplit(target)
                        assert url.path == '/v1/responses/' + fixture['rid'], label
                        query = {'beta': 'true'} if route == 'beta' else {}
                        if not lookup:
                            query['stream'] = 'true'
                            if i == len(paths) - 1:
                                query['starting_after'] = str(fixture['position'])
                        assert sorted(parse_qsl(url.query, keep_blank_values=True)) == sorted(query.items()), label
                    if version == 'new':
                        baseline = result['old'][tag][mode][key]
                        assert row['sent'] == baseline['sent'], label
                        if fixture['old'] == expected:
                            assert row == baseline, (label, row, baseline)
    changed = sum(case['old'] != case['new'] for case in cases.values())
    print(f'{len(cases) * 20} pairs, {changed * 20} corrected, no additional requests')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.sdk:
        data = collect(json.loads(args.sdk.read_bytes()), args.directory)
        args.output.write_text(json.dumps(data, separators=(',', ':')) + '\n')
    else:
        data = json.loads(gzip.decompress((HERE / 'observation.json.gz').read_bytes()))
    verify(data)
