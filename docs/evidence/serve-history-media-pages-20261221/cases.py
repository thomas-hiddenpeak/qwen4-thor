"""Exercise projections on one page after a committed cursor. Never fetch media."""
import gzip
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SELECT = 'message.input_image.image_url'


def cases(conversation):
    wire = json.load(gzip.open(ROOT/'serve-response-media-sources-20261218/wire.json.gz'))
    video = json.load(gzip.open(ROOT/'serve-tool-video-20261220/device.json.gz'))['messages']
    native = json.loads((Path(__file__).parent/'native.json').read_bytes())
    masked = json.loads(wire['masked.wire'])
    shown = json.loads(wire['include.wire'])
    image = shown['content'][0]
    file = dict(type='input_file', file_id=None, file_data='', filename='empty.txt')
    function, custom = 'function_call_output', 'custom_tool_call_output'
    old = dict(type='message', role='user', id='cursor', content=[dict(type='input_text', text='old')])
    prefix = dict(type=function, id='earlier', status='completed', call_id='call_1',
                  output='[{"type":"input_file","file_id":"bad/id"}]')
    records = []
    assert json.loads(wire['append-image.wire'])['data'] == [masked]
    assert dict(image, image_url=None) == masked['content'][0]
    for beta in ((False,) if conversation else (False, True)):
        def add(name, *, items=None, raw=None, reveal=False, ok=True, first=False, multi=False):
            if raw is None:
                raw = json.dumps(dict(object='list', data=items, first_id=items[0]['id'],
                                      last_id=items[-1]['id'], has_more=True))
            query = dict(limit=10, order='asc', include=[SELECT] if reveal else ['file_search_call.results'])
            records.append(dict(id='conv_page' if conversation else 'resp_page', code=200, raw=raw, query=query,
                                name=('beta/' if beta else '') + name, ok=ok, save=first, start=first,
                                beta=beta, after=not first, multi=not conversation and multi))

        def tool(name, parts, *, ok=False, kind=function, **options):
            row = dict(type=kind, id='next', call_id='call_2', output=parts)
            if kind == function or not conversation:
                row.update(status='completed')
            add(name, items=[prefix, row], ok=ok, **options)

        add('commit', items=[old], first=True)
        add('stored-file', raw=wire['append-file.wire'])
        add('masked', raw=wire['append-image.wire'])
        add('tool-video', raw=video['page'][1])
        add('shown', items=[shown], reveal=True, multi=True)
        add('leak', items=[prefix, shown], ok=False)
        add('masked-when-included', items=[masked], reveal=True, ok=False)
        for reveal in (False, True):
            for extra in ({}, {'image_url': None}):
                ref = dict(type='input_image', detail='original', file_id='file_p', **extra)
                add('reference-%d-%d' % (reveal, len(extra)), items=[dict(shown, content=[ref])], reveal=reveal)
        for name in ('no-image', 'two-sources', 'bad-id', 'bad-image', 'bad-file', 'credentials'):
            source = json.loads(wire[name+'.request'])['items'][1]['content']
            assert json.loads(wire[name+'.wire'])['error']['code'] == 'invalid_request'
            add('original-'+name, items=[prefix, dict(shown, content=source)], reveal=True, ok=False)
            tool('function-'+name, source)
            tool('custom-'+name, source, kind=custom, reveal=True)
        good = [image, file, dict(type='input_file', file_url='https://example.org/file?x=@'),
                dict(file, file_data='data:TEXT/PLAIN;CHARSET=UTF-8;BASE64,YWI=', filename='文'*341+'x'),
                dict(image, image_url='Zg==', prompt_cache_breakpoint=dict(mode='explicit', ttl='12h'))]
        tool('visible', good, ok=True)
        tool('custom-visible', good, ok=True, kind=custom)
        tool('string', json.dumps([dict(file, file_id='bad/id')]), ok=True, kind=custom)
        add('unrelated', items=[dict(id='shell', type='shell_call_output', output=[dict(type='input_file')])])
        add('not-url', items=[dict(masked, content=[dict(type='input_image', detail='auto')])], ok=False)
        for name, part in (
                ('missing', dict(type='input_file')), ('hidden', masked['content'][0]),
                ('wrong-kind', dict(image, type='input_text')), ('wrong-detail', dict(file, detail='original')),
                ('unknown', dict(file, extra=True)), ('missing-detail', dict(type='input_image', file_id='f')),
                ('id+url', dict(type='input_file', file_id='x', file_url='https://a')),
                ('url+data', dict(file, file_url='https://a')), ('id+data', dict(file, file_id='x')),
                ('null-data', dict(file, file_id='x', file_data=None)), ('null-url', dict(file, file_url=None)),
                ('filename-long', dict(file, filename='文'*342)), ('filename-null', dict(file, filename=None)),
                ('filename-control', dict(file, filename='a\nb')), ('null-cache', dict(file, prompt_cache_breakpoint=None)),
                ('null-ttl', dict(image, prompt_cache_breakpoint=dict(mode='explicit', ttl=None))),
                ('bad-mode', dict(image, prompt_cache_breakpoint=dict(mode='auto'))),
                ('overlong', dict(image, image_url='https://a/'+'文'*2728)),
                ('bad-file-url', dict(type='input_file', file_url='http:///a')),
                ('empty', dict(image, image_url='')), ('mime', dict(image, image_url='data:text/plain;base64,YQ==')),
                ('bad-format', dict(file, file_data='data:text/plain;base64,YWJ=')),
                ('short', dict(image, image_url='abc')), ('alphabet', dict(file, file_data='éAAA'))):
            tool(name, [image, part], kind=custom, multi=True)
        tool('object', image)
        tool('null-result', None)
        for label, record in native.items():
            if record['task']['op'] != 'resolve':
                continue
            ok = record['reply']['status'] == 200
            items = (record['reply']['value']['data'] if ok else
                     [prefix, dict(record['task']['body'][0], id='bad')])
            add('native-'+label, items=items, ok=ok, reveal=True)
        stored = native['conversation' if conversation else 'inputs']['reply']['value']
        add('native-stored', raw=json.dumps(stored))
        tool('last-good', [image], kind=custom, ok=True)
    assert len({r['name'] for r in records}) == len(records)
    return records
