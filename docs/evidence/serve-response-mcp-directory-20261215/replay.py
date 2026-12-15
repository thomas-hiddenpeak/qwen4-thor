"""Replay the captured project MCP wire through the six supported SDK releases."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import sys
import tarfile

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
WIRE = BASE / 'serve-mcp-business-20261116/business.tar.gz'
DRIVER = BASE / 'serve-responses-usage-reader-20261215/replay.py'


def cases():
    rows = {}
    with tarfile.open(WIRE) as archive:
        def sample(label):
            def read(suffix):
                return archive.extractfile(f'business-02/{label}.{suffix}').read().decode()
            request = json.loads(read('request.json'))['request']
            for tool in request['tools']:
                for name in ('authorization', 'headers', 'server_url', 'tunnel_id'):
                    tool.pop(name, None)
            return request, read('wire')

        for name in ('approval', 'approved', 'denied', 'lost-tool-receipt'):
            request, raw = sample(name)
            body = json.loads(raw)
            rows[name] = dict(request=request, raw=raw, include=[], id=body['id'], stream='',
                              valid=True, mode='direct', start=None, types=[i['type'] for i in body['output']],
                              answer=None)
        request, stream = sample('native-tunnel')
    events = [json.loads(line[6:]) for line in stream.splitlines() if line.startswith('data: {')]
    assert len(events) == 75 and events[-1]['type'] == 'response.completed'
    assert [e['sequence_number'] for e in events] == list(range(75))
    assert events[2]['item']['type'] == events[5]['item']['type'] == 'mcp_list_tools'
    resource = events[-1]['response']
    assert resource['output'][0] == events[5]['item'] and events[2]['item']['tools'] == []
    assert resource['output'][1]['name'] == 'read_project_record'
    get = dict(valid=True, mode='direct', start=None, stream='', include=[], request=request,
               id=resource['id'], raw=json.dumps(resource), types=[v['type'] for v in resource['output']],
               answer=None)

    def render(items):
        return ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n' for e in items)

    rows['complete'] = dict(get, mode='stream', stream=stream)
    rows['resume'] = dict(get, mode='stream', start=3, stream=render(events[4:]))
    rows['resume_terminal'] = dict(get, mode='stream', start=73, stream=render(events[74:]))
    rows['recover'] = dict(get, mode='lookup', stream=render(events[:6]))
    rows['recover_pending'] = dict(get, mode='lookup', stream=render(events[:4]))
    rows['direct'] = get
    for name in ('wrong_phase', 'wrong_id', 'wrong_index', 'start_full', 'changed_schema',
                 'changed_hint', 'changed_label', 'duplicate_phase', 'missing_done', 'no_catalog'):
        frames = deepcopy(events)
        if name == 'wrong_phase':
            frames[4]['type'] = 'response.mcp_list_tools.failed'
        elif name == 'wrong_id':
            frames[3]['item_id'] = 'mcpl_other'
        elif name == 'wrong_index':
            frames[4]['output_index'] = 1
        elif name == 'start_full':
            frames[2]['item']['tools'] = frames[5]['item']['tools']
        elif name == 'changed_schema':
            frames[5]['item']['tools'][0]['input_schema']['properties']['path']['const'] = 'docs/OTHER.md'
        elif name == 'changed_hint':
            frames[5]['item']['tools'][0]['annotations']['readOnlyHint'] = False
        elif name == 'changed_label':
            frames[2]['item']['server_label'] = 'another'
        elif name == 'duplicate_phase':
            frames[4]['type'] = frames[3]['type']
        elif name == 'missing_done':
            del frames[5]
        elif name == 'no_catalog':
            del frames[2:6]
        for n, event in enumerate(frames):
            event['sequence_number'] = n
        rows['sse/' + name] = dict(get, valid=False, mode='stream', stream=render(frames))
        if name == 'wrong_phase':
            rows['suffix/' + name] = dict(get, valid=False, mode='stream', start=3, stream=render(frames[4:]))
        if name in ('changed_hint', 'changed_schema'):
            rows['recover/' + name] = dict(get, valid=False, mode='lookup', stream=render(frames[:6]))

    for name in ('wrong_label', 'outside_filter', 'duplicate', 'failed_with_tools', 'unlisted',
                 'wrong_approval_label', 'read_only', 'unknown_request', 'empty_allow', 'hint_type'):
        row = deepcopy(rows['approval'])
        body = json.loads(row['raw'])
        catalog, proposal = body['output']
        tool, = catalog['tools']
        if name == 'wrong_label':
            catalog['server_label'] = 'another'
        elif name == 'wrong_approval_label':
            proposal['server_label'] = 'another'
        elif name == 'outside_filter':
            row['request']['tools'][0]['allowed_tools'] = {'tool_names': ['another']}
        elif name == 'duplicate':
            catalog['tools'].append(deepcopy(tool))
        elif name == 'failed_with_tools':
            catalog['error'] = 'upstream failed'
        elif name == 'unlisted':
            row['request']['tools'][0].pop('allowed_tools')
            row['request'].pop('tool_choice')
            proposal['name'] = 'another'
        elif name == 'read_only':
            row['request']['tools'][0]['allowed_tools'] = {'read_only': False}
        elif name == 'unknown_request':
            row['request']['tools'] = []
        elif name == 'empty_allow':
            row['request']['tools'][0]['allowed_tools'] = []
        elif name == 'hint_type':
            tool['annotations']['readOnlyHint'] = 'true'
        rows['stored/' + name] = dict(row, raw=json.dumps(body), valid=False)
    return rows


if __name__ == '__main__':
    plan, source, output = map(Path, sys.argv[1:])
    data = runpy.run_path(str(DRIVER))['capture'](json.loads(plan.read_bytes()), source, cases())
    with output.open('x') as f:
        json.dump(data, f, indent=2)
        f.write('\n')
    for sdk, report in data['results'].items():
        print(sdk, 'accepted', sum(v[0] for v in report.values()), 'of', len(report))
