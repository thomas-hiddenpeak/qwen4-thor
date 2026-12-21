"""Bind native function output examples to Responses and direct append targets."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
MEDIA = HERE.parent/'serve-history-media-pages-20261221'


def contents():
    examples = json.loads((MEDIA/'native.json').read_bytes())
    for key in ('image','cache','filename','data','location','inputs'):
        yield key, examples[key]['reply']['value']['data'][-1]['output'], 'input'
    yield 'null-text', [dict(type='input_text', text='a', prompt_cache_breakpoint=None)], 'input'
    yield 'null-file', [dict(type='input_file', file_id='file_ref', file_url=None)], 'input'
    yield 'normal', [dict(type='input_text', text='a', prompt_cache_breakpoint=dict(mode='explicit'))], 'both'
    yield 'image-ref', [dict(type='input_image', detail='low', file_id='file_ref')], 'both'
    yield 'file-data', [dict(type='input_file', file_id=None, file_data='YQ==', filename='a.txt')], 'both'
    for key in ('explicit-detail','conflict','empty','cache-false'):
        yield key, examples[key]['task']['body'][0]['output'], 'bad'
    for key, part in [('filename-control', dict(type='input_file', file_data='YQ==', filename='a\nb')),
                      ('foreign-key', dict(type='input_image', file_id='file_ref', file_url=None)),
                      ('image-empty', dict(type='input_image', image_url='')),
                      ('file-padding', dict(type='input_file', file_data='YB==')),
                      ('text-ttl', dict(type='input_text', text='x', prompt_cache_breakpoint=dict(mode='explicit', ttl=None)))]:
        yield key, [part], 'bad'


def cases():
    table = {}
    for custom in (False, True):
        tag = 'custom_tool_call' if custom else 'function_call'
        call = dict(type=tag, id='call_fixture', name='read', call_id='c')
        call.update(dict(input='go') if custom else dict(arguments='{}'))
        for name, value, kind in contents():
            result = dict(type=tag+'_output', call_id='c', output=value)
            for route in ('parent','bound','append'):
                conv = route != 'parent'
                req = dict(input='go', tools=[dict(type='custom' if custom else 'function', name='read')])
                reply = dict(id='resp_test', object='response', status='completed', output=[call])
                history = None
                if conv:
                    req['conversation'] = reply['conversation'] = dict(id='conv_test')
                    history = dict(inherited=dict(conversation='conv_test', items=[]))
                body = (dict(items=[result]) if route == 'append' else
                        dict(input=[result], **(dict(conversation='conv_test') if conv else dict(previous_response_id='resp_test'))))
                if route != 'append':
                    body['model'] = 'qwen3.8-flash-next'
                key = '/'.join([tag,name,route])
                table[key] = deepcopy(dict(request=req, resource=reply, results={'c':value}, history=history,
                                           route=route, body=body, old=kind=='both',
                                           ok=kind=='both' or kind=='input' and not custom and route!='append'))
    assert len(table) == 120
    return table


def native(binary, folder):
    trace = {}
    with tempfile.TemporaryDirectory(dir=folder) as tmp, subprocess.Popen(
            [binary, Path(tmp)/'data'], text=True, stdin=-1, stdout=-1) as child:
        for key, row in cases().items():
            if row['route'] == 'bound':
                continue
            # Resolve input arrays without dereferencing media. For direct
            # appends create a fresh owner before adding a matching pair.
            def send(task):
                print(json.dumps(task), file=child.stdin, flush=True)
                return json.loads(child.stdout.readline())
            if row['route'] == 'parent':
                task = dict(op='resolve', body=row['body']['input'])
            else:
                init = send(dict(op='POST', path='/v1/conversations', body={}))
                assert init['status'] == 200
                call = dict(row['resource']['output'][0])
                del call['id']
                task = dict(op='POST', path='/v1/conversations/'+init['value']['id']+'/items',
                            body=dict(items=[call] + row['body']['items']))
            trace[key] = send(task)
        child.stdin.close()
        assert child.wait(timeout=10) == 0
    return trace


def validate(trace):
    data = cases()
    assert set(trace) == {k for k,v in data.items() if v['route'] != 'bound'}
    for key, reply in trace.items():
        case = data[key]
        assert reply['status'] == (200 if case['ok'] else 400), (key, reply)
        if case['ok']:
            assert reply['value']['data'][-1]['output'] == case['results']['c']
    print(len(trace), 'native resolution and direct append observations')


if __name__ == '__main__':
    snapshots = native(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
    with Path(sys.argv[3]).open('x') as stream:
        json.dump(snapshots, stream, indent=2)
        stream.write('\n')
    validate(snapshots)
