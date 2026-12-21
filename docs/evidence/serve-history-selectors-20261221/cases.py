"""Native source rows plus explicit selector controls, no external web requests."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
OPTIONS = ('file_search_call.results', 'web_search_call.results', 'web_search_call.action.sources',
           'code_interpreter_call.outputs', 'computer_call_output.output.image_url',
           'reasoning.encrypted_content', 'message.output_text.logprobs', 'message.input_image.image_url')
ALL = (1 << len(OPTIONS)) - 1
MODES = (0, ALL, *(1 << i for i in range(8)), *(ALL ^ (1 << i) for i in range(8)))


def fields(mask):
    return [name for n, name in enumerate(OPTIONS) if mask & (1 << n)]


def rows():
    archive = HERE.parent/'serve-conversation-public-shapes-20261218'
    source = runpy.run_path(str(archive/'cases.py'))['native']()
    items = [source[k]['reply']['data'][0] for k in
             ('file-search','web-search','logs','screenshot','reasoning','answer')]
    # The original 0.1 parses as Decimal in Python. Keep the archived JSON
    # probe printer unchanged by using an integer score in this selector test.
    items[0]['results'][0]['score'] = 1
    items[1]['results'] = [dict(type='image_result', image_url='https://example.invalid/a.png',
                               source_website_url='https://example.invalid')]
    items[4]['encrypted_content'] = 'fixture'
    items[5]['content'][0]['logprobs'] = [dict(token='d', bytes=[100], logprob=0, top_logprobs=[])]
    path = HERE.parent/'serve-response-media-sources-20261218/wire.json.gz'
    items.append(json.loads(json.load(gzip.open(path))['include.wire']))
    return items


def capture(binary):
    data = {}
    items = rows()
    for kind in ('inputs','conversation'):
        lines = (json.dumps(dict(conversation=kind == 'conversation', items=items,
                                 query=dict(order='asc', limit=10, include=fields(i))))+'\n'
                 for i in range(ALL+1))
        output = subprocess.check_output([binary], text=True, input=''.join(lines), timeout=30)
        data[kind] = [json.loads(line) for line in output.splitlines()]
    return data


def check(data):
    original = rows()
    for kind in ('inputs','conversation'):
        assert len(data[kind]) == 256
        for mask, page in enumerate(data[kind]):
            items = deepcopy(original)
            for index, bit, key in [(0,1,'results'), (1,2,'results'), (2,8,'outputs'), (4,32,'encrypted_content')]:
                if not mask & bit:
                    items[index][key] = None
            if not mask & 4:
                del items[1]['action']['sources']
            if not mask & 16:
                del items[3]['output']['image_url']
            if not mask & 64:
                items[5]['content'][0]['logprobs'] = []
            if not mask & 128:
                items[6]['content'][0]['image_url'] = None
            assert page == dict(object='list', first_id=items[0]['id'], last_id=items[-1]['id'],
                                data=items, has_more=False), (kind, mask)


def cases(conversation):
    native = json.load(gzip.open(HERE/'native.json.gz'))['conversation' if conversation else 'inputs']
    records = []
    for beta in ((False,) if conversation else (False, True)):
        def add(label, mask, *, items=None, page=None, ok=True, first=False):
            if page is None:
                page = dict(object='list', first_id=items[0]['id'], last_id=items[-1]['id'],
                            data=items, has_more=first)
            records.append(dict(id='conv_view' if conversation else 'resp_view', code=200, raw=json.dumps(page),
                                query=dict(limit=10, order='asc', include=fields(mask)), ok=ok,
                                name=('beta/' if beta else '')+label, save=first, start=first,
                                after=not first, beta=beta, multi=not conversation and mask == ALL))

        def single(label, row, mask=ALL, *, ok=False):
            add(label, mask, items=[dict(type='compaction', id='cmp', encrypted_content='retained'), row], ok=ok)

        add('commit', 0, items=[dict(type='message', id='cursor', role='user', content='old')], first=True)
        for mask in MODES:
            add('native-'+str(mask), mask, page=native[mask])
        for i in range(7):
            add('overexposed-'+str(i), ALL ^ (1 << i), page=native[ALL], ok=False)
        file, web, code, screen, reasoning, message, _ = native[ALL]['data']
        for row in (file, web, code, reasoning):
            key = 'outputs' if row is code else 'encrypted_content' if row is reasoning else 'results'
            tag = row['type']
            single('null-'+tag, dict(row, **{key:None}), ok=True)
            single('object-'+tag, dict(row, **{key:{}}))
            if row is not reasoning:
                single('mixed-'+tag, dict(row, **{key:row[key]+[None]}))
                single('empty-'+tag, dict(row, **{key:[]}), ok=True)
        single('missing-code', {k:v for k,v in code.items() if k != 'outputs'})
        single('empty-secret', dict(reasoning, encrypted_content=''), 0)
        single('wrong-action', dict(web, action=[]))
        stored = json.loads((HERE/'no-action.json').read_bytes())
        absent = stored['reply']['value']
        assert stored['reply']['status'] == 200 and absent['data'] == stored['task']['body']['input']
        assert absent['data'] == [dict(type='web_search_call', id='ws_missing', status='failed')]
        add('absent-default', 0, page=absent)
        add('absent-sources', 4, page=absent)
        add('absent-all', ALL, page=absent)
        single('open', dict(web, action=dict(type='open_page', url=None)), ok=True)
        single('find', dict(web, action=dict(type='find_in_page', url='https://example.invalid', pattern='x')), ok=True)
        failed = absent['data'][0]
        single('null-action', dict(failed, action=None), 0)
        single('null-action-selected', dict(failed, action=None), ALL)
        single('unreported-results', dict(failed, results=[]), 4)
        single('unknown-action', dict(failed, action=dict(type='unknown')))
        single('empty-action', dict(failed, action={}))
        single('other-action', dict(web, action=dict(type='open_page', sources=[])))
        single('missing-screen', dict(screen, output=None))
        single('wrong-screen', dict(screen, output=dict(type='input_image', image_url='x')))
        for label, value in [('null',None), ('scalar',12), ('member',[None])]:
            single('sources-'+label, dict(web, action=dict(web['action'], sources=value)))
            single('screenshot-'+label, dict(screen, output=dict(screen['output'], image_url=value)))
            single('scores-'+label, dict(message, content=[dict(message['content'][0], logprobs=value)]))
        single('unselected-null-sources', dict(web, results=None, action=dict(type='search', sources=None)), 0)
        single('unselected-null-url', dict(screen, output=dict(screen['output'], image_url=None)), 0)
        single('legacy-message', dict(message, content=[dict(type='output_text', annotations=[], text='ok')]), 0, ok=True)
        single('missing-search', {k:v for k,v in file.items() if k != 'results'}, ok=True)
        single('selected-file', dict(screen, output=dict(type='computer_screenshot', file_id='file_1')), ok=True)
        single('opaque', dict(id='fn', type='function_call_output', output=json.dumps(web)), 0, ok=True)
        add('last-good', 0, page=native[0])
    assert len({r['name'] for r in records}) == len(records)
    return records


if __name__ == '__main__':
    pages = capture(sys.argv[1])
    check(pages)
    with Path(sys.argv[2]).open('xb') as out:
        out.write(gzip.compress(json.dumps(pages, separators=(',', ':')).encode(), mtime=0))
