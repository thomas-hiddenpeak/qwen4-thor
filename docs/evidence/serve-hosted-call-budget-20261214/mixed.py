"""Offline native Responses recordings and intentionally inconsistent variants."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import sys
import tarfile
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'serve-response-tool-policy-20261214'))
import replay
sys.path.insert(0, str(HERE))
import transports


def originals():
    rows = {}

    def add(name, wire, request=None):
        events = [json.loads(line[6:]) for line in wire.splitlines() if line.startswith('data: {')]
        resource = events[-1]['response'] if events else json.loads(wire)
        if request is None:
            # These archives carry raw program responses only. Project just the limit.
            request = dict(max_tool_calls=2)
        assert request['max_tool_calls'] == resource['max_tool_calls']
        rows[name] = dict(resource=resource, request=request, events=events, valid=True,
                          lookup=False, start=None, wire=wire)

    files = HERE.parent / 'serve-file-search-business-20261112'
    for key in ('hidden', 'included'):
        add('file-' + key, (files / (key + '.wire')).read_bytes().decode(),
            json.loads((files / (key + '.request.json')).read_bytes())['request'])
    for base, path, batch, keys in (
            ('web', 'serve-web-search-business-20261117/records.tar.gz',
             'business-03/', ('offline', 'included')),
            ('mcp', 'serve-mcp-business-20261116/business.tar.gz',
             'business-02/', ('approval', 'approved', 'denied', 'native-tunnel'))):
        with tarfile.open(HERE.parent / path) as archive:
            for key in keys:
                add(base + '-' + key, archive.extractfile(batch + key + '.wire').read().decode(),
                    json.load(archive.extractfile(batch + key + '.request.json'))['request'])
    for base, path, keys in (
            ('python', 'serve-program-python-20261212/execution-wire.json.gz',
             ('initial', 'stored', 'resume', 'replay')),
            ('shell', 'serve-program-shell-runtime-20261212/initial-wire.json.gz',
             ('auto', 'live', 'replay', 'resumed', 'stored', 'cancelled'))):
        data = json.loads(gzip.decompress((HERE.parent / path).read_bytes()))
        for key in keys:
            add(base + '-' + key, data[key])
    return rows


def matrix():
    rows = originals()
    def variant(name, base, valid=False):
        row = rows[name] = deepcopy(rows[base])
        row.pop('wire', None)
        row['valid'] = valid
        return row

    def combine(name, output, limit=1, valid=False):
        row = variant(name, 'file-included', valid)
        row['resource']['output'] = deepcopy(output)
        row['request'] = dict(max_tool_calls=limit)
        return row

    def event(row, kind, tool=None):
        return next(e for e in row['events'] if e['type'] == 'response.' + kind
                    and (not tool or e['item']['type'] == tool))

    def suffix(row, first):
        index = row['events'].index(first)
        row['start'] = row['events'][index-1]['sequence_number']
        row['events'] = row['events'][index:]

    def lookup(row, last):
        row['lookup'] = True
        row['events'] = row['events'][:row['events'].index(last)+1]

    def item(base, index=0):
        return rows[base]['resource']['output'][index]

    file, web = item('file-included'), item('web-included')
    approval = item('mcp-approval', 1)
    for name, other in [('web', web), ('approval', approval), ('approved', item('mcp-approved')),
                        ('denied', item('mcp-denied')), ('python', item('python-initial', 1))]:
        combine('mixed-' + name, [file, other])
        combine('allowed-' + name, [file, other], 2, True)
    combine('skipped-web', [file, dict(web, status='incomplete')], valid=True)
    combine('skipped-file', [dict(file, status='incomplete'), web], valid=True)
    combine('unfinished-web', [dict(web, status='in_progress')])
    combine('same-output-id', [file, dict(web, id=file['id'])], 2)
    for count in (64, 65):
        combine('cap-' + str(count), [dict(file, id='fs_' + str(i)) for i in range(count)],
                2147483647, count == 64)
    for base in ('python-initial', 'python-resume', 'shell-live', 'shell-resumed'):
        row = variant(base + '-limited', base)
        row['request']['max_tool_calls'] = 1
        if row['events']:
            for mode in ('suffix', 'lookup'):
                row = variant(base + '-' + mode, base + '-limited')
                if mode == 'suffix':
                    suffix(row, row['events'][-1])
                else:
                    lookup(row, event(row, 'output_item.added'))
    for name, source, tool in (('file', 'file-hidden', 'file_search_call'),
                               ('web', 'web-offline', 'web_search_call'),
                               ('mcp', 'mcp-native-tunnel', 'mcp_call'),
                               ('python', 'python-initial', 'code_interpreter_call'),
                               ('shell', 'shell-live', 'shell_call'),
                               ('result', 'shell-live', 'shell_call_output')):
        row = variant(name + '-start-id', source)
        event(row, 'output_item.added', tool)['item']['id'] += '_wrong'
        row = variant(name + '-changed-done', source)
        event(row, 'output_item.done', tool)['item']['status'] = 'in_progress'
        row = variant(name + '-late-suffix', source)
        end = event(row, 'output_item.done', tool)
        end['item']['id'] += '_wrong'
        suffix(row, end)
        row = variant(name + '-saved', source)
        first = event(row, 'output_item.added', tool)
        row['resource']['output'][first['output_index']]['id'] += '_wrong'
        lookup(row, first)
        row = variant(name + '-omitted', source)
        row['events'].remove(event(row, 'output_item.done', tool))
        for i, e in enumerate(row['events']):
            e['sequence_number'] = i
    for name, source, tag, field in (
            ('mcp', 'mcp-native-tunnel', 'mcp_call_arguments', 'arguments'),
            ('python', 'python-initial', 'code_interpreter_call_code', 'code'),
            ('shell', 'shell-live', 'shell_call_command', 'command')):
        for mode in ('delta', 'done', 'suffix', 'saved', 'partial', 'location'):
            row = variant(name + '-input-' + mode, source, valid=mode == 'partial')
            part = event(row, tag + ('.done' if mode == 'done' else '.delta'))
            if mode == 'done':
                part[field] += '!'
            elif mode == 'location':
                if name == 'shell':
                    part['command_index'] += 1
                else:
                    part['item_id'] += '_wrong'
            elif mode != 'partial':
                part['delta'] += '!'
            if mode in ('partial', 'suffix'):
                suffix(row, part)
            if mode in ('partial', 'saved'):
                lookup(row, part)
    for name, source, tool in [('web', 'web-offline', 'web_search_call'), ('file', 'file-hidden', 'file_search_call')]:
        row = variant(name + '-false-skip', source)
        end = event(row, 'output_item.done', tool)
        end['item']['status'] = row['resource']['output'][end['output_index']]['status'] = 'incomplete'
        row = variant(name + '-phase-id', source)
        event(row, tool + '.searching')['item_id'] += '_other'
    for field in ('name', 'server_label', 'arguments', 'approval_request_id'):
        row = variant('mcp-changed-' + field, 'mcp-native-tunnel')
        event(row, 'output_item.done', 'mcp_call')['item'][field] = 'changed'
    for field in ('container_id', 'code'):
        row = variant('interpreter-changed-' + field, 'python-initial')
        event(row, 'output_item.done', 'code_interpreter_call')['item'][field] += '_other'
    for field in ('name', 'server_label', 'arguments', None):
        row = variant('approval-' + (field or 'original'), 'mcp-approval', valid=field is None)
        first = deepcopy(approval)
        if field:
            first[field] += ' '
        row['events'] = [
            dict(type='response.created', sequence_number=0, response=dict(id=row['resource']['id'])),
            dict(type='response.output_item.added', sequence_number=1, output_index=1, item=first),
            dict(type='response.output_item.done', sequence_number=2, output_index=1, item=approval),
            dict(type='response.completed', sequence_number=3, response=row['resource'])]
    return rows


def run(mode, path):
    with patch.object(replay, 'matrix', matrix):
        if mode == 'sdk':
            return transports.run(json.loads(Path(path).read_bytes()), replay.transport())
        return replay.read(Path(path), mode)


if __name__ == '__main__':
    print(json.dumps(run(*sys.argv[1:]), indent=2))
