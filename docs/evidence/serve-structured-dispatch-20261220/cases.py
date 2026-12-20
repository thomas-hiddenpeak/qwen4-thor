"""Use the archived answer's complete message events and an isolated SDK handoff."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy
import tarfile

HERE = Path(__file__).resolve().parent
BASE = runpy.run_path(str(HERE.parent/'serve-responses-progress-20261219/verify.py'))


def cases():
    recording = json.loads(gzip.decompress(BASE['QUERY'].read_bytes()))['answer']
    events = [json.loads(s[6:]) for s in recording['body'].splitlines() if s.startswith('data: {')]
    message = events[4:-1]
    assert message[-1]['item']['content'][0]['text'] == '{"revision": 792}'
    cases = {}

    def add(name, body, flow, expected, before, *, original=None):
        reply = flow[-1]['response']
        calls = [x['call_id'] for x in reply['output']
                 if isinstance(x, dict) and x.get('type') in ('function_call', 'custom_tool_call')]
        modes = ('get', 'stream', 'numeric', 'lookup')
        for mode in modes if original else (*modes, 'key-json', 'key-stream'):
            cut = len(flow)-2 if mode == 'numeric' else 0
            wire = BASE['wire'](flow[cut:-1] if mode == 'lookup' else flow[cut:], cut)
            for beta in (False, True):
                key = name+'/'+mode+('-beta' if beta else '')
                assert key not in cases
                sent = dict(body, stream=False) if mode == 'key-json' else body
                cases[key] = dict(body=sent, rid=reply['id'], saved=json.dumps(reply),
                                  mode=mode, beta=beta, after=cut-1 if cut else None,
                                  wire=original if original and mode == 'stream' else wire,
                                  last=len(flow)-1, calls=calls, expected=expected, before=before)

    for kind in ('function', 'custom'):
        with tarfile.open(HERE.parent/'serve-async-business-20261113/business.tar.gz') as src:
            prefix = 'business-02/'+kind+'-call'
            request = json.load(src.extractfile(prefix+'.request.json'))['request']
            raw = src.extractfile(prefix+'.wire').read().decode()
        frames = [json.loads(line[6:]) for line in raw.splitlines() if line.startswith('data: {')]
        call, answer = frames[-1]['response']['output']
        assert call['async'] and answer['type'] == 'message'
        add(kind+'/native', request, frames, 'plain', 'plain', original=raw)

        for label in ('answer', 'reversed', 'refusal', 'implicit', 'async', 'async-last',
                      'update', 'child', 'root', 'mixed', 'invalid-flag', 'tool-only'):
            body, flow = BASE['tool'](kind)
            if kind == 'custom':
                body['text']['format'] = dict(type='json_schema', name='record', strict=True,
                    schema=dict(type='object', required=['revision'], additionalProperties=False,
                                properties=dict(revision=dict(type='integer'))))
            for event in flow:
                if 'response' in event:
                    event['response']['text'] = body['text']
            tool = flow[2:-1]
            if label in ('async', 'async-last', 'mixed', 'invalid-flag'):
                if label != 'invalid-flag':
                    body['tools'][0]['async'] = True
                tool[0]['item']['async'] = tool[-1]['item']['async'] = True
            if label == 'mixed':
                other = deepcopy(tool)
                body['tools'].append(dict(type=kind, name='other'))
                for e in other:
                    e['output_index'] = 1
                    if 'item' in e:
                        del e['item']['async']
                        e['item'].update(id='fc_second', call_id='second', name='other')
                    if 'item_id' in e:
                        e['item_id'] = 'fc_second'
                tool += other
            note = deepcopy(message)
            if label == 'refusal':
                note = [*note[:2], *note[-4:]]
                note[1]['part'] = dict(type='refusal', refusal='')
                note[2] = dict(type='response.refusal.delta', delta='Declined',
                               output_index=1, content_index=0, item_id=note[0]['item']['id'])
                note[3] = dict(type='response.refusal.done', refusal='Declined',
                               output_index=1, content_index=0, item_id=note[0]['item']['id'])
                note[-2]['part'] = dict(type='refusal', refusal='Declined')
                note[-1]['item']['content'] = [note[-2]['part']]
            for e in note:
                if 'item' in e and label != 'implicit':
                    e['item']['phase'] = 'commentary' if label == 'update' else 'final_answer'
                if label in ('child', 'root'):
                    e['agent'] = dict(agent_name='root/reader' if label == 'child' else 'root')
                    if 'item' in e:
                        e['item']['agent'] = e['agent']
                if label == 'mixed':
                    e['output_index'] = 2
            if label in ('reversed', 'async-last'):
                for e in tool:
                    e['output_index'] = 1
                for e in note:
                    e['output_index'] = 0
                output = note+tool
            else:
                output = tool if label == 'tool-only' else tool+note
            flow[-1]['response']['output'] = [e['item'] for e in output if e['type']=='response.output_item.done']
            expected = {'async':'both', 'child':'tool', 'update':'tool', 'tool-only':'tool'}.get(label, 'rejected')
            before = {'invalid-flag':'rejected','refusal':'tool','root':'tool'}.get(
                label, 'both' if expected == 'rejected' else expected)
            add(kind+'/'+label, body, [*flow[:2], *output, flow[-1]], expected, before)
    # Keep one actual dispatch and vary its sibling only. Changed event
    # contents are meaningful on a stream, not on a separate JSON retrieval.
    result = dict(type='function_call_output', id='out', call_id='call_878',
                  status='completed', output='record')
    seal = dict(type='compaction', id='seal', encrypted_content='record')
    for label, extra in [
            ('null', None), ('array', []), ('string', 'bad'), ('missing', {}),
            ('unknown', dict(type='unknown_call', id='other')),
            ('history', dict(type='configuration_update', id='other')),
            ('collision', result), ('wrong-family', dict(result, type='custom_tool_call_output')),
            ('prior', dict(result, call_id='prior')), ('bad-seal', dict(type='compaction', id='seal')),
            ('seal', seal), ('changed', seal), ('lost', seal),
            ('declarations', dict(type='additional_tools', id='t', role='developer', tools=[])),
            ('approval', dict(type='mcp_approval_response', id='m', approval_request_id='request',
                              request_id='request', approve=True))]:
        body, flow = BASE['tool']('function')
        terminal = flow[-1]['response']
        if label in ('seal','changed','lost','collision','prior','declarations','approval'):
            flow.insert(-1, dict(type='response.output_item.done', output_index=1, item=extra))
        if label != 'lost':
            terminal['output'].append(dict(seal, encrypted_content='different') if label == 'changed' else extra)
        allowed = label in ('prior','seal','declarations','approval')
        add('sibling/'+label, body, flow, 'tool' if allowed else 'rejected', 'tool')
    # Bind supplemental records from their first publication. A caller
    # reading only the final resource cannot see changes in the prefix.
    for label in ('progress', 'owner', 'owner-eof', 'unchanged', 'collision', 'reasoning',
                  'seal-ok', 'seal-empty', 'seal-id', 'seal-duplicate', 'seal-orphan'):
        body, flow = BASE['tool']('function')
        terminal = flow[-1]['response']
        if label == 'progress':
            flow[1]['response'] = dict(flow[1]['response'], output=[result])
        elif label in ('owner','owner-eof','unchanged'):
            prior = dict(result, call_id='prior')
            flow.insert(-1, dict(type='response.output_item.added', output_index=1,
                                item=prior if label == 'unchanged' else result))
            if label != 'owner-eof':
                flow.insert(-1, dict(type='response.output_item.done', output_index=1, item=prior))
            terminal['output'].append(prior)
        elif label == 'collision':
            terminal['output'].append(dict(type='computer_call', id='c', call_id='call_878',
                                           pending_safety_checks=[], status='completed'))
        elif label == 'reasoning':
            terminal['output'].append(dict(type='reasoning', id='rs', status='completed', summary='bad'))
        else:
            progress = dict(type='response.compaction.compacting', output_index=0,
                            item_id='other' if label == 'seal-id' else 'seal')
            if label == 'seal-orphan':
                flow.insert(2, progress)
            else:
                for event in flow[2:-1]:
                    event['output_index'] = 1
                empty = dict(seal, encrypted_content='')
                final = empty if label == 'seal-empty' else seal
                flow[2:2] = [dict(type='response.output_item.added', output_index=0, item=empty),
                             progress, dict(type='response.output_item.done', output_index=0, item=final)]
                if label == 'seal-duplicate':
                    flow.insert(4, progress)
                terminal['output'].insert(0, final)
        allowed = label in ('seal-ok','unchanged')
        add('review/'+label, body, flow, 'tool' if allowed else 'rejected', 'tool')
    for label, item in [
            ('empty-action', dict(type='computer_call', id='c', call_id='', pending_safety_checks=[],
                                  status='completed')),
            ('empty-approval', dict(type='mcp_approval_response', id='a', approval_request_id='',
                                    request_id='', approve=True))]:
        body, flow = BASE['tool']('function')
        if label == 'empty-approval':
            # The complete answer is readable on its own. No pending call
            # is needed to make an explicitly empty result key invalid.
            flow[2:-1] = deepcopy(message)
            flow[-1]['response']['output'] = [item, message[-1]['item']]
            index = 0
        else:
            flow[-1]['response']['output'].append(item)
            index = 1
        position = 2 if index == 0 else len(flow)-1
        flow[position:position] = [dict(type='response.output_item.'+step, output_index=index, item=item)
                                   for step in ('added','done')]
        add('review/'+label, body, flow, 'rejected', 'tool' if index else 'answer')
    for name, row in cases.items():
        if name.startswith('review/reasoning/') and row['mode'] not in ('get','key-json'):
            row['before'] = 'rejected'
        if name.startswith(('review/progress/', 'review/owner/', 'review/owner-eof/',
                            'review/seal-id/', 'review/seal-duplicate/', 'review/seal-orphan/',
                            'sibling/seal/')):
            visible = row['mode'] in ('stream','lookup','key-stream')
            if name.startswith('review/owner-eof/') and row['mode']=='numeric':
                visible = True
            row['expected'] = 'rejected' if visible else 'tool'
        if name.startswith(('sibling/changed/', 'sibling/lost/')) and row['mode'] in ('get','key-json'):
            row['expected'] = 'tool'
        if '/answer/' in name and row['mode'] in ('stream','lookup'):
            fixed = cases[name.split('/')[0]+'/tool-only/stream']
            assert fixed['body'] == row['body'] and fixed['rid'] == row['rid']
            first = fixed['wire'].split('\r\n\r\n', 2)
            assert row['wire'].split('\r\n\r\n', 2)[:2] == first[:2]
            row['repair'] = first[2]
    return cases


if __name__ == '__main__':
    print(json.dumps(cases()))
