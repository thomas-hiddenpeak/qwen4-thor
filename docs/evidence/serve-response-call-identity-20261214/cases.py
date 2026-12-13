"""Native direct, namespaced, asynchronous, mixed and program child call events."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
EVIDENCE = HERE.parent
NAMES = EVIDENCE / 'serve-tool-identity-business-20261112/business-03'
ASYNC = EVIDENCE / 'serve-async-tools-cpu-20261113/native-output'
PROGRAM = EVIDENCE / 'serve-programmatic-business-20261113/original.tar.gz'
MIXED = EVIDENCE / 'serve-responses-core-20261108/cpu-output-01/responses/tools.wire'
MOD = EVIDENCE / 'serve-moderation-business-20261110'


def originals():
    def add(raw, request=None):
        events = [json.loads(line[6:]) for line in raw.splitlines() if line.startswith(b'data: {')]
        item = events[-1]['response'] if events else json.loads(raw)
        if events:
            assert [ev['sequence_number'] for ev in events] == list(range(len(events)))
        body = {k: v for k, v in (request or item).items() if k in ('tools', 'moderation')}
        assert body['tools']
        return dict(events=events, resource=item, request=body, valid=True,
                    start=None, lookup=False, wire=raw.decode())
    rows = {}
    for name in ('namespace-function', 'namespace-custom', 'truncated'):
        raw = gzip.decompress((NAMES / (name + '.wire.gz')).read_bytes())
        request = json.loads(gzip.decompress((NAMES / (name + '.request.json.gz')).read_bytes()))
        rows[name] = add(raw, request['request'])
    for name in ('function', 'custom'):
        payload = json.loads(gzip.decompress((NAMES / (name + '-follow.request.json.gz')).read_bytes()))
        result = payload['request']['input'][0]
        item = rows['namespace-' + name]['resource']['output'][0]
        assert (item['type'] + '_output', item['call_id']) == (result['type'], result['call_id'])
        rows['async-' + name] = add((ASYNC / ('async-' + name + '.wire')).read_bytes())
    with tarfile.open(PROGRAM) as archive:
        for kind in ('function', 'custom'):
            payload = json.load(archive.extractfile(kind + '.request.json'))
            rows['program-' + kind] = add(archive.extractfile(kind + '.wire').read(), payload['request'])
    rows['reviewed'] = add((MOD / 'tool.wire').read_bytes(),
        json.loads((MOD / 'tool.request.json').read_bytes())['request'])
    rows['mixed'] = add(MIXED.read_bytes(), {'tools': [
        {'type': 'function', 'name': 'lookup'}, {'type': 'custom', 'name': 'lookup'}]})
    return rows


def cases():
    rows = originals()

    def make(name, base='namespace-function', valid=False):
        item = rows[name] = deepcopy(rows[base])
        del item['wire']
        item['valid'] = valid
        return item

    def find(name, kind, base='namespace-function', valid=False):
        row = make(name, base, valid)
        return next(e for e in row['events'] if e['type'] == 'response.' + kind)

    end = 'function_call_arguments.done'
    delta = 'function_call_arguments.delta'
    find('legacy-name', end, valid=True)['name'] = 'read_project_record'
    find('wrong-name', end)['name'] = 'other'
    find('wrong-id', delta)['item_id'] = 'fc_other'
    find('wrong-index', end)['output_index'] = 1
    find('bad-index', delta)['output_index'] = False
    find('namespace-swap', 'output_item.done')['item']['namespace'] = 'catalog'
    find('bad-call-id', 'output_item.added')['item']['call_id'] = 'call_other'
    find('async-swap', 'output_item.done', 'async-function')['item']['async'] = False
    find('changed-delta', delta)['delta'] = 'wrong'
    find('invalid-delta', delta)['delta'] = 42
    find('wrong-end', end)['arguments'] = '{}'
    find('custom-changed', 'custom_tool_call_input.done', 'namespace-custom')['input'] += '!'
    find('custom-id', 'custom_tool_call_input.delta', 'namespace-custom')['item_id'] = 'ctc_other'
    find('review-mismatch', end, 'reviewed')['arguments'] = '{}'
    find('mixed-cross', 'custom_tool_call_input.delta', 'mixed')['output_index'] = 0
    for key, value in [('name', 'other'), ('id', 'other'), ('call_id', 'other'),
                       ('namespace', 'catalog'), ('status', 'in_progress'), ('arguments', '{}')]:
        make('terminal-' + key)['resource']['output'][0][key] = value
    make('terminal-dropped')['resource']['output'].clear()
    program = make('bad-caller', 'program-custom')['resource']['output'][-1]
    program['caller']['caller_id'] = 'other'
    program = make('lost-caller', 'program-function')['resource']['output'][-1]
    program['caller'].pop('caller_id')
    for key in ('call_id', 'id'):
        items = make('duplicate-' + key, 'program-function')['resource']['output']
        copy = deepcopy(items[-1])
        copy['id' if key == 'call_id' else 'call_id'] = 'other'
        items.append(copy)
    for label, kind, duplicate in [('missing-end', end, False), ('duplicate-end', end, True),
            ('missing-add', 'output_item.added', False), ('missing-item-end', 'output_item.done', False),
            ('duplicate-add', 'output_item.added', True)]:
        events = make(label)['events']
        index = next(i for i, ev in enumerate(events) if ev['type'] == 'response.' + kind)
        if duplicate:
            events.insert(index, deepcopy(events[index]))
        else:
            events.pop(index)
        for j, event in enumerate(events):
            event['sequence_number'] = j
    for label, valid in [('suffix', True), ('bad-suffix', False), ('lookup', True), ('bad-lookup', False)]:
        row = make(label, valid=valid)
        if 'suffix' in label:
            row.update(events=row['events'][8:], start=7)
        else:
            row.update(events=row['events'][:8], lookup=True)
        if not valid:
            row['events'][-4 if 'suffix' in label else -1]['delta'] = 'wrong'
    return rows


if __name__ == '__main__':
    rows = cases()
    print(len(rows), sum(r['valid'] for r in rows.values()),
          [(k, len(v['events'])) for k, v in rows.items() if 'wire' in v])
