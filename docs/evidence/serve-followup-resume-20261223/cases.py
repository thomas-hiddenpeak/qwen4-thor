"""Use the captured video SSE and an explicitly constructed stream from the document JSON."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / 'serve-followup-structured-20261222'


def frame(event):
    return 'event: ' + event['type'] + '\r\ndata: ' + json.dumps(event, ensure_ascii=False) + '\r\n\r\n'


def make(source):
    for task, saved in source.items():
        row = deepcopy(saved)
        row['body']['stream'] = True
        if task == 'video':
            lines = row['reply'].split('\r\n\r\n')
            assert not lines.pop()
            events = [json.loads(e.split('data: ', 1)[1]) for e in lines]
            chunks = [s + '\r\n\r\n' for s in lines]
            cut = 3
        else:
            final = row['reply']
            start = dict(final, status='in_progress', completed_at=None, output=[], usage=None)
            call, message = final['output']
            part, = message['content']
            mcp = dict(output_index=0, item_id=call['id'])
            content = dict(output_index=1, item_id=message['id'], content_index=0)
            events = []

            def add(kind, **fields):
                events.append(dict(type='response.' + kind, sequence_number=len(events), **fields))

            add('created', response=start)
            add('in_progress', response=start)
            add('output_item.added', output_index=0, item=dict(call, arguments='', status='in_progress', output=None))
            add('mcp_call.in_progress', **mcp)
            add('mcp_call_arguments.delta', **mcp, delta=call['arguments'])
            add('mcp_call_arguments.done', **mcp, arguments=call['arguments'])
            add('mcp_call.completed', **mcp)
            add('output_item.done', output_index=0, item=call)
            add('output_item.added', output_index=1, item=dict(message, content=[], status='in_progress'))
            add('content_part.added', **content, part=dict(part, text=''))
            add('output_text.delta', **content, delta=part['text'], logprobs=[])
            add('output_text.done', **content, text=part['text'], logprobs=[])
            add('content_part.done', **content, part=part)
            add('output_item.done', output_index=1, item=message)
            add('completed', response=final)
            chunks = [frame(e) for e in events]
            cut = 1
        assert [e['sequence_number'] for e in events] == list(range(len(events)))
        assert events[-1]['type'] == 'response.completed'
        row['prefix'] = events[:cut]
        row['reply'] = ''.join(chunks[cut:])
        row['after'] = cut - 1
        row.update(outcome='ok', calls=1 + len(row['pages']), mode='resume')
        yield task + '/ok', row
        if task == 'video':
            earlier = dict(row, after=0, prefix=events[:1], reply=''.join(chunks[1:]))
            yield task + '/queued', earlier
        else:
            incomplete = dict(events[-1], sequence_number=2)
            yield task + '/missing-items', dict(row, reply=chunks[1] + frame(incomplete), outcome='invalid', calls=1)
            swapped = deepcopy(row)
            for page in swapped['pages']:
                for item in page['data']:
                    if item['type'] == 'mcp_approval_response':
                        item['approve'] = False
            yield task + '/approval', dict(swapped, outcome='invalid', calls=4)

        # Existing JSON GET and replay-only POST control paths.
        for mode in ('get', 'key'):
            control = deepcopy(saved)
            if mode == 'get':
                control['reply'] = events[-1]['response']
            control.update(mode=mode, outcome='ok', calls=row['calls'])
            yield task + '/' + mode, control

        for case in ('scope', 'request', 'owner', 'limit'):
            yield task + '/' + case, dict(row, outcome='invalid', calls=0)
        tail = ''.join(chunks[cut:-1])
        yield task + '/gap', dict(row, reply=''.join(chunks[cut+1:]), outcome='invalid', calls=1)
        yield task + '/no-terminal', dict(row, reply=tail, outcome='invalid', calls=1)
        yield task + '/disconnect', dict(row, reply='disconnect', outcome='lost', calls=1)
        for case in ('format', 'wrong-id', 'failed'):
            last = deepcopy(events[-1])
            end = last['response']
            if case == 'format':
                end['text']['format']['name'] = 'foreign'
            elif case == 'wrong-id':
                end['id'] = 'resp_other'
            else:
                last['type'] = 'response.failed'
                end.update(status='failed', completed_at=None,
                           error=dict(code='server_error', message='interrupted'))
            yield task + '/' + case, dict(row, reply=tail + frame(last), outcome='invalid', calls=1)
        changed = deepcopy(row)
        changed['pages'][-1]['data'][-1]['output'] = 'other result'
        yield task + '/result', dict(changed, outcome='invalid')
        prefix = deepcopy(row)
        prefix['pages'][0]['data'][0]['id'] = prefix['pages'][0]['first_id'] = 'item_other'
        yield task + '/prefix', dict(prefix, outcome='invalid', calls=2)
        yield task + '/last-lost', dict(row, outcome='lost')
        yield task + '/retry', dict(row, retry=True)


def cases():
    rows = runpy.run_path(str(BASE / 'cases.py'))['cases']()
    return dict(make({'video': rows['key/video/capture'], 'doc': rows['get/allow/captured']}))
