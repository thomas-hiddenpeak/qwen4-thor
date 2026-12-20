"""Derive transport-only tool windows from the captured standard and beta responses."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
CAPTURE = HERE.parent/'serve-sdk-routes-20261126/compact-six-sdk-wire-20261130.json'


def tools():
    fn = dict(type='function_call', id='fc', call_id='one', name='read_record',
              arguments='{}', status='completed')
    image = dict(type='input_image', image_url='https://example.com/chart.png', detail='auto')
    plot = dict(type='function_call_output', id='fo', call_id='one', status='completed',
                output=[image, dict(type='input_text', text='chart caption')])
    raw = dict(type='custom_tool_call', id='cc', call_id='two', name='lookup',
               input='version', status='completed')
    file = dict(type='input_file', file_id='file_doc', filename='release.txt')
    doc = dict(type='custom_tool_call_output', id='co', call_id='two', status='completed', output=[file])
    program = dict(type='program', id='pc', call_id='parent', code='return 1', fingerprint='fixture')
    done = dict(type='program_output', id='po', call_id='parent', result='1', status='completed')
    caller = dict(type='program', caller_id='parent')
    called, result = [dict(item, caller=caller) for item in (fn, plot)]
    definition = dict(type='function', name='lookup', parameters={}, strict=False,
                      allowed_callers=['direct'], output_schema={'type':'string'})
    extra = dict(type='additional_tools', role='developer', id='add', tools=[definition])
    search = dict(type='tool_search_call', execution='client', id='find', call_id='find_call',
                  status='completed', arguments={'query':'read'})
    found = dict(type='tool_search_output', execution='client', id='found', call_id='find_call',
                 status='completed', tools=[dict(definition, name='read_record')])
    server = dict(search, execution='server', call_id=None)
    loaded = dict(found, execution='server', call_id=None)
    mcp = dict(type='mcp_call', id='mcp1', name='read', arguments='{}', status='failed',
               server_label='project')
    error = dict(type='http_error', code=503, message='fixture')
    yield 'original', [], True
    yield 'function-image', [fn, plot], True
    yield 'custom-file', [raw, doc], True
    yield 'interleaved', [fn, raw, doc, plot], True
    yield 'pending', [{**fn, 'async':True}], True
    yield 'program', [program, done], True
    yield 'program-child', [program, called, result, done], True
    yield 'definitions', [extra], True
    yield 'discovery', [search, found, fn, plot], True
    yield 'client-progress', [search, dict(found, id='progress', status='in_progress'), found], True
    yield 'server-progress', [server, dict(loaded, id='progress', status='in_progress'), loaded], True
    yield 'incomplete', [server, dict(loaded, status='incomplete', tools=[])], True
    yield 'server-pair', [server, dict(server, id='next'), loaded, dict(loaded, id='next_result')], True
    yield 'old-error', [dict(mcp, error=json.dumps(error))], True
    yield 'structured-error', [dict(mcp, error=error)], True
    for name, span in [
        ('orphan', [plot]), ('reverse', [plot, fn]), ('repeat', [fn, plot, dict(plot, id='other')]),
        ('id-reuse', [fn, dict(plot, id='fc')]), ('missing-id', [dict(fn, id='')]),
        ('call-reuse', [fn, dict(raw, call_id='one')]),
        ('wrong-kind', [fn, dict(doc, call_id='one')]), ('wrong-status', [fn, dict(plot, status=5)]),
        ('wrong-type', [fn, dict(plot, output=[dict(image, detail=9)])]),
        ('missing-caller-id', [program, dict(called, caller={'type':'program'})]),
        ('lost-caller', [program, called, plot]),
        ('unknown-parent', [called, result]), ('after-parent', [program, done, called]),
        ('orphan-program-result', [done]), ('wrong-parent', [program, dict(done, call_id='other')]),
        ('repeated-program-result', [program, done, dict(done, id='other')]),
        ('wrong-definition', [dict(extra, tools=[dict(definition, output_schema='bad')])]),
        ('wrong-discovery', [search, dict(found, tools=[dict(definition, name=3)])]),
        ('wrong-role', [dict(extra, role='user')]),
        ('orphan-client', [found]), ('orphan-server', [loaded]),
        ('wrong-search-id', [search, dict(found, call_id='changed')]),
        ('duplicate-client', [search, found, dict(found, id='again')]),
        ('duplicate-server', [server, loaded, dict(loaded, id='again')]),
        ('unclosed-search', [search, dict(found, status='in_progress')]),
        ('unclosed-server', [server]), ('missing-search-id', [dict(search, call_id=None), found]),
        ('unexpected-id', [dict(server, call_id='extra'), loaded]),
        ('unexpected-result-id', [server, dict(loaded, call_id='extra')]),
        ('duplicate-search-id', [search, found, dict(search, id='next'), dict(found, id='next2')]),
    ]:
        yield name, span, False
    for prefix, span, required in (
        ('fn', [fn], ['id', 'call_id', 'status', 'arguments']),
        ('plot', [fn, plot], ['id', 'call_id', 'status', 'output']),
        ('raw', [raw], ['id', 'call_id', 'status', 'input']),
        ('doc', [raw, doc], ['id', 'call_id', 'status', 'output']),
        ('program', [program], ['id', 'call_id', 'fingerprint', 'code']),
        ('done', [program, done], ['id', 'call_id', 'result', 'status']),
        ('extra', [extra], ['id', 'role', 'tools']),
        ('search', [search], ['id', 'execution', 'arguments', 'status']),
        ('found', [search, found], ['id', 'execution', 'tools', 'status']),
    ):
        for key in required:
            item = span[-1].copy()
            del item[key]
            yield prefix+'-no-'+key, [*span[:-1], item], False

    # Review of the original candidate also exercised native program children
    # that use shell or patch actions, and historical assistant attachments.
    header = dict(caller=caller, status='completed')
    shell = dict(type='shell_call', id='sh', call_id='run', environment=None, **header,
                 action=dict(commands=['fixture'], timeout_ms=None, max_output_length=None))
    shell_result = dict(type='shell_call_output', id='so', call_id='run', max_output_length=None,
                        output=[dict(stdout='ok', stderr='', outcome=dict(type='exit', exit_code=0))], **header)
    patch = dict(type='apply_patch_call', id='ap', call_id='edit', **header,
                 operation=dict(type='delete_file', path='fixture.txt'))
    patched = dict(type='apply_patch_call_output', id='ao', call_id='edit', output='ok', **header)
    for child, output in [(shell, shell_result), (patch, patched)]:
        tag = child['type']
        yield tag, [program, child, output, done], True
        yield tag+'-orphan', [child, output], False
        yield tag+'-late', [program, done, child, output], False
        yield tag+'-lost', [program, child, dict(output, call_id='unknown'), done], False
        yield tag+'-unfinished', [program, dict(child, status='in_progress'), output], False
        yield tag+'-direct-output', [program, child, dict(output, caller={'type':'direct'})], False
    yield 'unfinished-result', [program, shell, dict(shell_result, status='in_progress')], False
    yield 'unfinished-child', [program, dict(called, status='in_progress')], False
    named = dict(fn, namespace='project')
    yield 'named', [named, dict(plot, name=fn['name'], namespace='project')], True
    yield 'wrong-namespace', [named, dict(plot, namespace='other')], False
    yield 'wrong-name', [named, dict(plot, name='other')], False
    yield 'invalid-namespace', [raw, dict(doc, namespace=3)], False
    yield 'search-overlap', [search, found, dict(fn, call_id='find_call')], False
    yield 'empty-search-id', [dict(search, id=''), found], False
    yield 'duplicate-search-item', [search, dict(found, id=search['id'])], False
    original = dict(image, detail='original')
    assistant = dict(type='message', id='msg_attachment', role='assistant', status='completed',
                     phase='commentary', content=[dict(type='input_text', text='seen'),
                     dict(type='input_file', filename='note.txt', file_data='QUJD')])
    yield 'assistant', [assistant], True
    yield 'assistant-image', [assistant, fn, dict(plot, output=[original])], True
    yield 'user-image', [dict(assistant, role='user', phase=None, content=[original])], True
    yield 'custom-image', [raw, dict(doc, output=[original])], True
    generated = dict(type='output_text', text='seen', annotations=[])
    yield 'mixed', [dict(assistant, content=[*assistant['content'], generated])], False
    yield 'bad-image-detail', [raw, dict(doc, output=[dict(original, detail='invalid')])], False
    yield 'missing-detail', [fn, dict(plot, output=[dict(type='input_image', file_id='file_chart')])], False


def cases(tag):
    captures = json.loads(CAPTURE.read_bytes())[tag]['rows']
    for capture in captures[:2]:
        assert capture['path'] == '/v1/responses/compact' and capture['status'] == 200
        original = capture['reply']
        route = 'beta' if capture['query'] == 'beta=true' else 'standard'
        for name, span, valid in tools():
            window = original
            if span:
                # Do not suggest these synthetic combinations are authenticated by a server.
                memory = dict(original['output'][-1], encrypted_content='fixture-only')
                window = dict(original, output=[*original['output'][:-1], *span, memory])
            yield dict(key=route+'/'+name, valid=valid, request=capture['body'],
                       query=capture['query'], window=window)
