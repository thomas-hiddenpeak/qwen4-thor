"""Record keyed conversation appends and their lookups in an isolated disk worker."""
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PIN = HERE.parent / 'serve-invocation-type-20261217' / 'unit.json.gz'


def examples():
    call = dict(type='function_call', call_id='one', name='read', arguments='{}')
    out = dict(type='function_call_output', call_id='one', output='42')
    direct = dict(type='direct')
    parent = dict(type='program', caller_id='p')
    yield 'direct', [dict(call, caller=direct, **{'async': True}), dict(out, caller=direct)], ''
    yield 'program', [dict(call, caller=parent), dict(out, caller=parent)], ''
    yield 'implicit', [dict(call, namespace='docs'),
                       dict(out, call_id=None, name='read', namespace=None)], ''
    yield 'parallel', [call, dict(call, namespace='docs', call_id='two'),
                       dict(out, call_id=None, namespace='docs'), dict(out, call_id=None)], ''
    yield 'mixed', [dict(call, caller=parent), dict(call, call_id='two'),
                    dict(out, caller=parent, call_id=None), dict(out, call_id=None)], ''
    yield 'status', [dict(call, status='in_progress')], ''
    yield 'custom', [dict(type='custom_tool_call', name='read', call_id='two', input='raw'),
                     dict(type='custom_tool_call_output', call_id='two', output='42')], ''
    yield 'array', [call, dict(out, output=[dict(type='input_text', text='42')])], ''
    for name, part in [
            ('file', dict(type='input_file', file_id='file_a')),
            ('bytes', dict(type='input_file', filename='a.txt', file_data='QQ==')),
            ('image_file', dict(type='input_image', file_id='file_a', detail='auto')),
            ('audio', dict(type='input_audio', input_audio=dict(format='wav', data='QQ==')))]:
        yield name, [dict(role='user', content=[part])], ''
    image = dict(type='input_image', image_url='data:image/png;base64,AQ==', detail='auto')
    score = dict(token='A', logprob=-0.5, bytes=[65], top_logprobs=[])
    citation = dict(type='file_citation', file_id='file_a', filename='a.txt', index=1)
    output = dict(type='output_text', text='A', annotations=[citation], logprobs=[score])
    messages = [dict(role='user', content=[image]),
                dict(type='message', id='msg_a', role='assistant', status='completed', content=[output])]
    yield 'hidden', messages, ''
    yield 'visible', messages, ('?include%5B%5D=message.input_image.image_url'
                                 '&include%5B%5D=message.output_text.logprobs')
    yield 'scores', messages, '?include=message.output_text.logprobs'
    yield 'default', [dict(type='message', id='msg_b', role='assistant', status='completed', content=[
        dict(type='output_text', text='A', annotations=[])])], '?include[]=message.output_text.logprobs'


    yield 'history', [dict(out, call_id=None)], ''
    yield 'ref', [dict(id='history_call'), dict(out, call_id=None)], ''
    yield 'existing', [dict(call, call_id='two'), dict(out, id='history_result', call_id=None)], ''
    yield 'late', [call, dict(out, output='old'), dict(call, call_id='two'), dict(out, call_id=None)], ''
    yield 'explicit_program', [dict(call, caller=parent), dict(out, caller=direct)], ''
    yield 'prior_custom', [dict(type='custom_tool_call', name='user', id='custom_one', call_id='custom',
                                input='raw', status='completed')], ''
    yield 'custom_parent', [dict(type='custom_tool_call', name='user', call_id='custom',
                                  caller=parent, input='raw')], ''
    yield 'async_false', [dict(call, **{'async': False}), out], ''
    yield 'nulls', [dict(call, caller=None, namespace=None, status=None), dict(out, caller=None)], ''
    yield 'id_only', [dict(type='item_reference', id='history_call')], ''
    proposal = dict(type='mcp_approval_request', id='proposal', server_label='project',
                    name='read', arguments='{}')
    decision = dict(type='mcp_approval_response', approval_request_id='proposal', approve=False)
    yield 'approval', [proposal, decision], ''
    yield 'mcp', [dict(type='mcp_list_tools', id='listing', server_label='project',
                       tools=[dict(name='read', input_schema=dict(type='object'))]),
                  dict(proposal, type='mcp_call', id='m', status='completed', output='record')], ''
    function = dict(type='function', name='read', output_schema=dict(type='integer'))
    yield 'search', [dict(type='tool_search_call', call_id='s', arguments={}),
                     dict(type='tool_search_output', call_id='s', tools=[function])], ''
    yield 'declare', [dict(type='additional_tools', role='developer', tools=[function])], ''
    mcp = dict(type='mcp', server_label='docs', server_url='https://docs.invalid/mcp',
               headers={'X-Test': 'public-fixture'}, authorization='fixture')
    yield 'private', [dict(type='additional_tools', role='developer', tools=[mcp])], ''
    policy = dict(type='allowlist', allowed_domains=['docs.invalid'],
                  domain_secrets=[dict(domain='docs.invalid', name='key', value='fixture')])
    box = dict(type='auto', network_policy=policy)
    yield 'sandbox', [dict(type='additional_tools', role='developer',
                           tools=[dict(type='code_interpreter', container=box)])], ''
    yield 'shell', [dict(type='shell_call', call_id='s', action=dict(commands=['read notes'])),
                    dict(type='shell_call_output', call_id='s', output=[
                        dict(stdout='record', stderr='', outcome=dict(type='exit', exit_code=0))])], ''
    yield 'patch', [dict(type='apply_patch_call', call_id='p', status='completed',
                         operation=dict(type='delete_file', path='notes.md')),
                    dict(type='apply_patch_call_output', call_id='p', status='failed', output='absent')], ''
    yield 'local', [dict(type='local_shell_call', id='b', call_id='lb', status='completed',
                         action=dict(type='exec', command=['read'], env={'LANG': 'zh'})),
                    dict(type='local_shell_call_output', id='lb', output='record')], ''
    yield 'program_run', [dict(type='program', id='prog', call_id='proc', code='pass', fingerprint='fp'),
                          dict(type='program_output', id='res', call_id='proc',
                               status='completed', result='42')], ''
    reasoning = dict(type='reasoning', id='rs', status='completed', summary=[],
                     encrypted_content='opaque')
    screen = dict(type='computer_call_output', call_id='ui', id=None,
                  acknowledged_safety_checks=None,
                  output=dict(type='computer_screenshot', image_url=image['image_url']))
    code = dict(type='code_interpreter_call', id='run', code='print(7)', status='completed',
                container_id='cntr_project', outputs=[dict(type='logs', logs='7')])
    search = dict(type='file_search_call', id='fs', status='completed', queries=['q'],
                  results=[dict(file_id='file_a', filename='a.txt', score=0.5, text='A')])
    web = dict(type='web_search_call', id='ws', status='completed',
               action=dict(type='search', query='q', queries=['q'],
                           sources=[dict(type='url', url='https://docs.invalid')]))
    for name, row, selector in [('reason', reasoning, 'reasoning.encrypted_content'),
                                ('screen', screen, 'computer_call_output.output.image_url'),
                                ('code', code, 'code_interpreter_call.outputs'),
                                ('search_files', search, 'file_search_call.results'),
                                ('web', web, 'web_search_call.action.sources')]:
        yield name, [row], ''
        yield name+'_full', [row], '?include='+selector



    yield 'local_history', [dict(type='local_shell_call_output', id='out_local', output='ok')], ''
    yield 'code_history', [dict(code, id='history_box', outputs=None)], '?include=code_interpreter_call.outputs'
    yield 'seal', [dict(proposal, type='mcp_call', id='m2', status='failed',
                        error='{"type":"mcp_tool_execution_error","content":{"code":"denied"}}'),
                   dict(type='compaction', id='seal', encrypted_content='q4tc1:seal:q4t1:example')], ''


def seed(name):
    call = dict(type='function_call', call_id='one', name='read', arguments='{}', id='history_call')
    out = dict(type='function_call_output', call_id='one', output='42', id='history_result')
    if name == 'local_history':
        return dict(items=[dict(type='local_shell_call_output', id='out_local', call_id='older', output='ok')])
    if name == 'code_history':
        return dict(items=[dict(type='code_interpreter_call', id='history_box', code='print(7)',
                                status='completed', container_id='cntr_project',
                                outputs=[dict(type='logs', logs='7')])])
    if name in ('history', 'ref', 'id_only'):
        return dict(items=[call])
    if name == 'existing':
        return dict(items=[call, out])
    return {}


def capture(exe, work, names=()):
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    assert digest == json.loads(gzip.decompress(PIN.read_bytes()))['link']['disk_sha256']
    records = {}
    with tempfile.TemporaryDirectory(dir=work) as tmp, subprocess.Popen(
            [exe, Path(tmp)/'objects'], stdin=-1, stdout=-1, text=True) as worker:
        def post(path, body, key=''):
            print(json.dumps(dict(op='POST', path=path, body=body, key=key)),
                  file=worker.stdin, flush=True)
            return json.loads(worker.stdout.readline())

        for name, items, query in examples():
            if names and name not in names:
                continue
            separate = name in ('existing', 'local_history', 'code_history', 'ref', 'id_only')
            if separate:
                assert post('/v1/conversations', seed(name))['status'] == 200
            conv = post('/v1/conversations', {} if separate else seed(name))
            assert conv['status'] == 200, conv
            path = '/v1/conversations/' + conv['value']['id'] + '/items' + query
            key, body = 'write-' + name, dict(items=items)
            write = post(path, body, key)
            replay = None
            if write['status'] == 200:
                replay = post(path, dict(body, q4t_replay_only=True), key)
                assert write == replay
            records[name] = dict(path=path, key=key, body=body, write=write, replay=replay)
            print(name, write['status'], write['message'], write['value'] if not replay else '')
        worker.stdin.close()
        assert worker.wait(timeout=10) == 0
    return dict(disk_sha256=digest, records=records)


if __name__ == '__main__':
    target = Path(sys.argv[2])
    with target.open('x') as stream:
        json.dump(capture(Path(sys.argv[1]).resolve(), target.parent, sys.argv[3:]), stream)
