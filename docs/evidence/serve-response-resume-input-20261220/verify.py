"""Check a recorded program answer and controlled function/custom streams. No network."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / 'serve-chat-stored-presence-20261220'
CROSS = HERE.parent / 'serve-response-checkpoint-20261216'
PROGRESS = HERE.parent / 'serve-responses-progress-20261219'
STOCK = runpy.run_path(str(PROGRESS / 'verify.py'))
TAGS = set(STOCK['TAGS'])


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()) if path.suffix == '.gz' else path.read_bytes())


def cases(cross, side):
    rows = STOCK['fixtures']()
    source = rows['query-complete']
    assert source['request']['input'][0]['output'] == '{"revision": 792}'
    assert source['new'] == '{"revision": 792}'

    def add(label, base, changed, valid=False):
        for mode in ('signed', 'live'):
            rows[f'{label}-{mode}'] = dict(base, mode=mode, resume=changed, valid=valid)

    request = source['request']
    for field in ('instructions', 'temperature', 'max_output_tokens', 'reasoning',
                  'stream_options', 'store'):
        reduced = request.copy()
        del reduced[field]
        add('drop-' + field, source, reduced)
    for key in ('top_p', 'truncation', 'background', 'metadata'):
        add('explicit-null-' + key, source, dict(request, **{key: None}))
    for name, result in [('edited', '{"revision": 1}'), ('empty', ''), ('spelling', '{"revision":792}')]:
        altered = deepcopy(request)
        altered['input'][0]['output'] = result
        add(name, source, altered)
    add('same', source, deepcopy(request), valid=True)
    reordered = dict(reversed(list(request.items())))
    reordered['input'] = [dict(reversed(list(request['input'][0].items())))]
    add('reordered', source, reordered, valid=True)

    for kind in ('function', 'custom'):
        base = rows[kind + '-complete']
        add(kind + '-text', base, dict(base['request'], input='another question'))
        add(kind + '-same', base, dict(base['request']), valid=True)
        source_image = [dict(role='user', content=[dict(type='input_image', file_id='file_A')])]
        image = dict(base, request=dict(base['request'], input=source_image))
        change = deepcopy(image['request'])
        change['input'][0]['content'][0]['file_id'] = 'file_B'
        add(kind + '-media', image, change)
        add(kind + '-original-media', image, deepcopy(image['request']), valid=True)

    # Additional native options can change the operation without an echo
    # in the stored resource. Keep the same wire bytes in these controls.
    extra = dict(seed=1234, personality='friendly', image=dict(context_compression='disabled'),
                 access_programs={}, context_management=[dict(type='compaction', compact_threshold=3000)])
    changes = dict(seed=5678, personality='pragmatic', image=dict(context_compression='auto'),
                   access_programs=dict(cyber='standard'),
                   context_management=[dict(type='compaction', compact_threshold=6000)])
    for kind in ('query', 'function', 'custom'):
        original = rows[kind + '-complete']
        options = dict(original['request'], **extra)
        base = dict(original, request=options)
        add(kind + '-native-options', base, dict(options), valid=True)
        for key, value in changes.items():
            add(kind + '-changed-' + key, base, dict(options, **{key: value}))

    # Present the other package's genuine checkpoint for the same program.
    # Neither reader may silently turn the mismatch into a numeric cursor.
    other = cross['new' if side == 'old' else 'old']
    number, token = other['exports']['node-7.47.0']['program']
    assert number == source['position']
    rows['other-package'] = dict(source, token=token)
    return rows


def collect(work, config):
    sys.path.insert(0, str(CROSS))
    import replay
    cross = {}
    result = {}
    for side, info in [('old', PRIOR), ('new', HERE)]:
        root = work / side
        manifest = read(info/'readback.json')
        assert sha256((work/(side+'.tar.gz')).read_bytes()).hexdigest() == manifest['final_archive_sha256']
        for path, digest in manifest['files'].items():
            assert sha256((root/path).read_bytes()).hexdigest() == digest
        cache = work / (side+'-signed.json.gz')
        if not cache.exists():
            data = replay.run(config, root/'tools/serve_responses', 'signed')
            cache.write_bytes(gzip.compress(json.dumps(data).encode(), mtime=0))
        cross[side] = read(cache)

    for side in ('old', 'new'):
        payload = json.dumps(cases(cross, side)).encode()
        root = work / side

        def run(tag):
            sdk = config['sdks'][tag]
            cmd = ([sdk, '-IB', HERE/'read.py', root] if tag.startswith('python-') else
                   [config['node'], HERE/'read.mjs', root, sdk])
            out = json.loads(subprocess.check_output(cmd, input=payload, timeout=90))
            assert out.pop('tag') == tag
            return tag, out

        with ThreadPoolExecutor(max_workers=3) as pool:
            result[side] = dict(pool.map(run, sorted(TAGS)))
    return dict(cross=cross, recovery=result)


def verify(data):
    root = HERE.parents[2]
    source = (root/'src/server/responses_plan.cpp').read_text().split('Status ParseResponsesEnvelope(')[1]
    native = set(re.findall(r'"([a-z_0-9]+)"', source.split('InputFields(request,')[1].split('}')[0]))
    defs = read(root/'docs/serve-application-v1.schema.json')['$defs']
    shape = defs['agent_history_response_create']
    if '$ref' in shape:
        shape = defs[shape['$ref'].split('/')[-1]]
    assert len(native) == 40 and native == set(shape['properties']) - {'q4t_replay_only'}
    previous, current = (read(p/'readback.json') for p in (PRIOR, HERE))
    assert previous['final_archive_sha256'] == current['previous_archive_sha256']
    assert previous['files'].keys() == current['files'].keys() and len(current['files']) == 8
    assert sorted(k for k,v in previous['files'].items() if current['files'][k] != v) == current['changed'] == [
        'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    baseline = read(PROGRESS/'observation.json.gz')['new']
    peers = read(CROSS/'observations.json.gz')['signed']['results']
    counts = dict(fixed=0, retained=0, mismatch=0, prior=0, cross=0)
    tokens = []
    for side, package in [('old', previous), ('new', current)]:
        signed = data['cross'][side]
        assert signed['readers'] == {Path(p).name:v for p,v in package['files'].items() if 'stream_client.' in p}
        assert set(signed['results']) == set(signed['exports']) == TAGS
        exports = signed['exports']['node-7.47.0']
        assert all(v == exports for v in signed['exports'].values())
        tokens.append(exports['program'][1])
        for tag, row in signed['results'].items():
            assert row['from_sdk'] in TAGS and row['from_sdk'].split('-')[0] != tag.split('-')[0]
            assert row['decisions'].keys() == peers[tag]['decisions'].keys()
            for key, decision in row['decisions'].items():
                expected = peers[tag]['decisions'][key]
                assert decision[:2] == expected[:2]
                if decision[0] == 'accept':
                    assert decision[2] == 'closed'
                else:
                    assert decision[2]
                counts['cross'] += 1
        clients = data['recovery'][side]
        assert set(clients) == TAGS
        fixtures = cases(data['cross'], side)
        for tag, modes in clients.items():
            assert set(modes) == ({'sync', 'asynchronous'} if tag.startswith('python-') else {'node'})
            for mode, actual in modes.items():
                assert set(actual) == {name + route for name in fixtures for route in ('/beta', '/ordinary')}
                prior = baseline[tag][mode]
                for key, result in actual.items():
                    label = side, tag, mode, key
                    if key in prior:
                        assert result == prior[key], (label, result, prior[key])
                        counts['prior'] += 1
                        continue
                    name, route = key.split('/')
                    case = fixtures[name]
                    sample = name.split('-')[0] if name.startswith(('function-', 'custom-')) else 'query'
                    control = prior[sample + '-complete/' + route]
                    mismatch = name == 'other-package'
                    accepted = not mismatch and (side == 'old' or case['valid'])
                    if accepted:
                        assert result == control and result['terminal'] and result['value'], (label, result)
                        if side == 'new':
                            counts['retained'] += 1
                    else:
                        assert 'changed' in result['error'] and not result['terminal'], (label, result)
                        assert result['sequence'] == 1 and result['value'] is None, (label, result)
                        # The old helper opened the GET before checking the token.
                        sent = control['sent'] if side == 'old' and mismatch else control['sent'][:1]
                        assert result['sent'] == sent, (label, result)
                        counts['mismatch' if mismatch else 'fixed'] += 1
    assert tokens[0] != tokens[1]
    assert counts == dict(fixed=1280, retained=360, mismatch=40, prior=1000, cross=180), counts
    print('Responses resume input:', counts)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run without optimization')
    if len(sys.argv) == 3:
        directory = Path(sys.argv[1]).resolve()
        data = collect(directory, read(Path(sys.argv[2])))
        output = json.dumps(data, separators=(',', ':')).encode()
        (directory/'observations.json.gz').write_bytes(gzip.compress(output, mtime=0))
    else:
        assert len(sys.argv) == 1
        data = read(HERE/'observations.json.gz')
    verify(data)
