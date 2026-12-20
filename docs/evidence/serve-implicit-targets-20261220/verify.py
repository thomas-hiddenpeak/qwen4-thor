"""Compare a CPU-only native selector with single-lookup SDK observations."""
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / 'serve-original-result-recovery-20261219'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
with gzip.open(BASE / 'observations.json.gz') as stream:
    prior = json.load(stream)
originals = runpy.run_path(str(BASE / 'cases.py'))['fixtures'](prior['samples'])


def cases():
    first = dict(type='function_call', name='lookup', call_id='first', arguments='{}')
    custom = dict(type='custom_tool_call', name='scan', call_id='first', input='query')
    second = dict(first, name='version', call_id='second')
    p = dict(type='program', caller_id='p')
    q = dict(type='program', caller_id='q')
    owned = dict(first, caller=p)
    answer = dict(type='function_call_output', call_id='first', caller=p, output='old')
    wrong = dict(answer, caller=q)
    other = dict(first, name='version', namespace='api')
    for shape, content in [('text', 'v1'), ('typed', [dict(type='input_text', text='v1')])]:
        out = dict(type='function_call_output', name='version', output=content)
        explicit = dict(out, call_id='second')
        all_names = dict(out, name=None, namespace=None, call_id=None)
        for name, prefix in [
            ('duplicate', [first, custom]), ('reverse', [custom, first]),
            ('namespaced', [other, first]), ('custom', [custom, custom]),
            ('partial', [dict(first, status='incomplete'), custom]),
            ('elsewhere', [owned, dict(custom, caller=q)]),
            ('answered', [owned, answer, dict(custom, caller=q)]),
            ('owner', [owned, wrong]), ('owner-direct', [owned, dict(answer, caller=None)]),
        ]:
            for suffix, result in [('infer', out), ('null', dict(out, call_id=None)), ('explicit', explicit)]:
                # The old reader already rejected two visible 'version' candidates.
                ambiguous = name == 'namespaced' and suffix != 'explicit'
                yield shape, name + '-' + suffix, prefix + [second, result], [], suffix != 'explicit', ambiguous
        for name, rows in [
            ('unused', [first, dict(custom, call_id='fresh'), second, out]),
            ('later', [second, out, first, custom]),
            ('explicit-before-call', [explicit, second]),
            ('matched-owner', [owned, answer, second, all_names]),
            ('distinct-owner', [dict(second, call_id='p1', caller=p), second, all_names]),
            ('direct', [dict(second, caller=dict(type='direct')), out]),
            ('consumed', [first, dict(answer, caller=None), second, all_names]),
            ('namespace', [other, second, dict(out, namespace='')]),
            ('incomplete', [dict(other, status='incomplete'), second, out]),
            ('two', [second, first, out, dict(all_names, name='lookup')]),
            ('pending-program', [dict(second, caller=p), dict(out, caller=p)]),
        ]:
            yield shape, name, rows, [], False, False
        yield shape, 'hidden', [out], [second], False, False
        yield shape, 'ambiguous', [other, second, out], [], True, True
        yield shape, 'invalid-parent', [dict(out, caller=dict(p, caller_id=''))], [second], True, False
        yield shape, 'no-name', [dict(out, name='')], [second], True, False
        yield shape, 'mismatch', [second, out], [], False, True
        yield shape, 'content', [second, out], [], False, True
        custom_out = dict(type='custom_tool_call_output', call_id='second', output='archived')
        for suffix, result in [('omit', out), ('null', dict(out, call_id=None))]:
            for label, incoming, error_index in [
                ('future', [result, second], 0),
                ('repeat', [result, explicit], 1),
                ('custom-first', [custom_out, result], 0),
                ('custom-last', [result, custom_out], 1),
                ('program-result', [result, dict(explicit, caller=q)], 1),
                ('later-private', [result, dict(second, caller=q)], None),
                ('unrelated', [result, first], None),
            ]:
                yield shape, 'review-' + label + '-' + suffix, incoming, [second], error_index, False
        yield shape, 'review-no-history', [out, second], [], 0, False
        yield shape, 'review-explicit-only', [custom_out, explicit], [], None, False
        # Each later implicit output proves that a previously invisible
        # invocation existed. Distinguish required matches from unknown fields.
        next_out = dict(out, name='lookup')
        for origin, owner in [('direct', None), ('program', p)]:
            start = dict(out, caller=owner)
            earlier = dict(second, caller=owner)
            for kind, child in [('function', second), ('custom', dict(custom, call_id='second'))]:
                for variant, target in [('implicit', next_out), ('explicit', dict(next_out, call_id='first'))]:
                    label = '-'.join(('multi', origin, kind, variant))
                    inputs = [start, dict(child, caller=q), first, target]
                    yield shape, label, inputs, [earlier], 3 if variant == 'implicit' else None, False
            for location in ('hidden', 'visible'):
                for label, selector, right, overlap in [
                    ('any', dict(name=None), {}, True),
                    ('null', dict(name=None, namespace=None, call_id=None), {}, True),
                    ('space', dict(name=None, namespace='api'), dict(namespace='api'), True),
                    ('all', dict(name=None, namespace='api'), dict(namespace='api', call_id=None), True),
                    ('unknown', dict(name=None, namespace='api'), {}, False),
                    ('distinct', dict(name=None, namespace='api'), dict(namespace='other'), False),
                    ('different-name', {}, {}, False),
                    ('other-owner', dict(name=None), dict(caller=q), False),
                    ('explicit', dict(name=None), dict(call_id='first'), False),
                ]:
                    left = dict(earlier, namespace='api')
                    second_owner = right.get('caller', owner)
                    # An explicit fragment need not have a historical call.
                    history = [] if label == 'explicit' else [
                        dict(first, caller=second_owner, namespace=right.get('namespace', 'other'))]
                    inputs = []
                    (history if location == 'hidden' else inputs).append(left)
                    inputs += [dict(start, **selector), dict(next_out, caller=second_owner) | right]
                    name = '-'.join(('multi', origin, location, label))
                    yield shape, name, inputs, history, (len(inputs) - 2 if overlap else None), False
        yield shape, 'multi-later-visible', [dict(out, name=None), first, next_out], [second], None, False
        yield shape, 'multi-same-name', [out, dict(out, namespace='api')], [
            second, dict(first, name='version', namespace='api')], 0, False
        yield shape, 'multi-same-name-unknown', [dict(out, namespace=''), out], [
            second, dict(first, name='version', namespace='api')], None, False


def canonical(item, index):
    row = dict(item, id=f'i{index}')
    if row['type'] in ('function_call', 'function_call_output'):
        row.setdefault('status', 'completed')
    if row['type'] == 'function_call_output':
        for k in ('call_id', 'name', 'namespace'):
            if row.get(k) is None:
                row.pop(k, None)
    return row


def fixtures():
    rows, requests, expected = [], [], []
    for shape, name, items, history, conflict, rejected in cases():
        data = [canonical(item, i) for i, item in enumerate(items)]
        requests.append(json.dumps([[canonical(item, f'h{i}') for i, item in enumerate(history)], data]))
        keys = []
        for row in data:
            if row['type'] == 'function_call_output':
                is_first = row.get('name') == 'lookup' or (name.startswith('multi-same-name') and keys)
                keys.append(row.setdefault('call_id', 'first' if is_first else 'second'))
        if name == 'mismatch':
            data[-1]['call_id'] = 'changed'
        if name == 'content':
            data[-1]['output'] = 'changed'
        page = dict(object='list', data=data, has_more=False, first_id='i0', last_id=data[-1]['id'])
        key = shape + '/' + name
        rows.append(dict(name=key, body=dict(items=items), reply=page, posts=1, local=None,
                         target='/v1/conversations/conv_replay/items', key='original'))
        review = name.startswith(('review-', 'multi-'))
        error = conflict if review else (len(items) - 1 if conflict else None)
        native = f'400 invalid_request items[{error}].call_id' if error is not None else 'ok ' + ' '.join(keys)
        expected.append((key, native, not rejected, error is None and not rejected))
    return rows, requests, expected


def observe(work, paths):
    rows, requests, _ = fixtures()
    data = json.dumps(dict(writes=originals['writes'], rows=rows + originals['rows'])).encode()
    native = subprocess.check_output([work/'selector'], text=True, timeout=30,
                                     input='\n'.join(requests) + '\n').splitlines()

    def execute(tag):
        captures = {}
        for name in ('old', 'first', 'second', 'new', 'bound'):
            root = work / ('new' if name == 'bound' else name)
            payload = json.dumps(originals).encode() if name == 'bound' else data
            command = ([paths[tag], '-IB', BASE/'targets.py', root, name] if tag.startswith('python-')
                       else ['node', BASE/'targets.mjs', root, paths[tag], name])
            result = json.loads(subprocess.check_output(command, input=payload, timeout=90))
            assert list(result) == [tag]
            captures[name] = result[tag]
        return tag, captures

    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(native=native, sdk=dict(pool.map(execute, TAGS)))


def verify(record):
    _, _, checks = fixtures()
    assert len({name for name, *_ in checks}) == len(checks)
    assert record['native'] == [reply for _, reply, *_ in checks]
    assert set(record['sdk']) == set(TAGS)
    total = corrected = controls = replay = 0
    for tag, captures in record['sdk'].items():
        modes = ('sync', 'async') if tag.startswith('python-') else ('async',)
        assert set(captures) == {'old', 'first', 'second', 'new', 'bound'}
        assert captures['bound'] == prior['sdk'][tag]['bound']
        replay += len(captures['bound']) + len(prior['sdk'][tag]['unbound'])
        for pack, index in [('old', 2), ('first', 3), ('second', 3), ('new', 3)]:
            expected = []
            for mode in modes:
                for case in checks:
                    accept = case[index] or (pack == 'first' and '/review-' in case[0])
                    if pack in ('first', 'second') and '/multi-' in case[0]:
                        accept = True
                    expected.append([mode, case[0], accept, 1])
                expected.extend([row for row in prior['sdk'][tag]['unbound'] if row[0] == mode])
            actual = captures[pack]
            assert len(actual) == len(expected)
            for got, want in zip(actual, expected):
                assert got == want, (tag, pack, got, want)
        total += len(modes) * len(checks)
        corrected += len(modes) * sum(old and not new for _, _, old, new in checks)
        controls += len(modes) * sum(new for _, _, _, new in checks)
    previous = json.loads((HERE.parent / 'serve-call-history-20261220/readback.json').read_bytes())
    pins = json.loads((HERE/'readback.json').read_bytes())
    assert previous['final_archive_sha256'] == pins['previous_archive_sha256'] != pins['final_archive_sha256']
    first = json.loads((HERE/'first.json').read_bytes())
    assert first['previous_archive_sha256'] == previous['final_archive_sha256']
    assert first['final_archive_sha256'] != pins['final_archive_sha256']
    assert first['files'].keys() == pins['files'].keys()
    assert sorted(k for k in pins['files'] if pins['files'][k] != first['files'][k]) == pins['changed']
    second = json.loads((HERE/'second.json').read_bytes())
    assert second['previous_archive_sha256'] == previous['final_archive_sha256']
    assert second['final_archive_sha256'] not in {pins['final_archive_sha256'], first['final_archive_sha256']}
    assert second['files'].keys() == pins['files'].keys()
    assert sorted(k for k in pins['files'] if pins['files'][k] != second['files'][k]) == pins['changed']
    assert len(pins['files']) == 8 and pins['files'].keys() == previous['files'].keys()
    assert sorted(k for k in pins['files'] if pins['files'][k] != previous['files'][k]) == pins['changed']
    assert pins['changed'] == ['tools/serve_responses/stream_client.' + ext for ext in ('mjs', 'py')]
    print(len(checks), 'native,', total, 'pairs,', corrected, 'corrected,', controls, 'valid,', replay, 'regressions')


if __name__ == '__main__':
    if len(sys.argv) == 3:
        work = Path(sys.argv[2]).resolve()
        for root, manifest in [('new', HERE/'readback.json'), ('first', HERE/'first.json'), ('second', HERE/'second.json'),
                               ('old', HERE.parent/'serve-call-history-20261220/readback.json')]:
            for rel, digest in json.loads(manifest.read_bytes())['files'].items():
                assert sha256((work/root/rel).read_bytes()).hexdigest() == digest
        captured = observe(work, json.loads(Path(sys.argv[1]).read_bytes()))
        (work/'observations.json.gz').write_bytes(gzip.compress(json.dumps(captured).encode(), mtime=0))
    else:
        with gzip.open(HERE/'observations.json.gz') as stream:
            captured = json.load(stream)
    verify(captured)
