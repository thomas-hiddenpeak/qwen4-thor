"""Hold the original tool evidence constant while changing only the reader's view."""
from copy import deepcopy
from pathlib import Path
import gzip
import json
import tarfile

BASE = Path(__file__).resolve().parents[1]
FILES = BASE/'serve-file-search-business-20261112'
PYTHON = BASE/'serve-responses-interpreter-visibility-20261209/responses.tar.gz'
WEB = BASE/'serve-web-search-image-results-20261209/native-http.tar.gz'
FILE = 'file_search_call.results'
LOGS = 'code_interpreter_call.outputs'
URLS = 'web_search_call.action.sources'
IMAGES = 'web_search_call.results'


def read(path, name):
    with tarfile.open(path) as archive:
        return archive.extractfile('primary/'+name).read()


def events(raw):
    rows = [json.loads(s[6:]) for s in raw.splitlines() if s.startswith(b'data: {')]
    assert [v['sequence_number'] for v in rows] == list(range(len(rows)))
    for row in rows:
        if 'response' in row:
            row['response']['background'] = True
    rows[0]['response']['status'] = 'queued'
    rows.insert(1,dict(deepcopy(rows[0]),type='response.queued'))
    for n,row in enumerate(rows):
        row['sequence_number'] = n
    return rows


def samples():
    body = json.loads((FILES/'included.request.json').read_bytes())['request']
    raw = json.loads((FILES/'included.wire').read_bytes())
    assert len(raw['output'][0]['results'])==2
    hidden = deepcopy(raw)
    hidden['output'][0]['results'] = None
    yield 'file', FILE, body, raw, hidden

    body = json.loads(read(PYTHON,'included-create.request.json'))
    raw = json.loads(read(PYTHON,'included-get-included.wire'))
    hidden = json.loads(read(PYTHON,'included-get-default.wire'))
    assert raw['output'][0]['outputs'][0]['logs']=='730\n'
    yield 'python', LOGS, body, raw, hidden

    body = json.loads(read(WEB,'create.request.json'))
    raw = json.loads(read(WEB,'sources-only.wire'))
    hidden = json.loads(read(WEB,'get-default.wire'))
    assert raw['output'][0]['action']['sources'][0]['url'].endswith('/project/release')
    yield 'web', URLS, body, raw, hidden


def cases():
    rows = {}

    def add(rule, request, snapshot, valid=True, *, include=None, stream=None):
        mode = 'cancel' if include is None else 'get' if stream is None else 'resume'
        for route in ('ordinary','beta'):
            key = '/'.join((source,rule,mode,route))
            assert key not in rows
            row = dict(body=deepcopy(request),id=rid,mode=mode,beta=route=='beta',valid=valid,
                       saved=json.dumps(snapshot))
            if include is not None:
                row['include'] = list(include)
            if stream is not None:
                row['wire'] = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n'
                                     for e in stream)
                row['last'] = stream[-1]['sequence_number']
            rows[key] = row

    for source,select,body,raw,hidden in samples():
        rid = raw['id']
        assert hidden['id']==rid
        for record in (body,raw,hidden):
            record['background'] = True
        selected = dict(body,include=[select])
        default = dict(body,include=[])
        add('redacted',selected,hidden,include=[])
        add('selected',default,raw,include=[select])
        add('leaked',default,raw,False,include=[])
        add('lost',selected,hidden,False,include=[select])
        add('finished',default,raw)
        add('requested',selected,raw)
        add('missing',default,hidden,False)
        add('wrong-id',selected,dict(raw,id='resp_other'),False)
        add('invalid-selector',dict(default,include=[1]),raw,False)
        # A completed action survives cancellation of the following turn.
        item = raw['output'][0]
        stopped = dict(raw,status='cancelled',completed_at=None,usage=None,output=[item])
        watching = dict(default,stream=True)
        add('closed',watching,stopped)
        add('closed-missing',watching,dict(stopped,output=hidden['output'][:1]),False)
        unfinished = deepcopy(hidden['output'][0])
        unfinished['status'] = 'incomplete'
        if source=='web':
            unfinished['action']['sources'] = []
        add('interrupted',watching,dict(stopped,output=[unfinished]))
        add('premature',watching,dict(stopped,output=[dict(item,status='incomplete')]),False)
        add('unfinished-time',watching,dict(stopped,completed_at=raw['completed_at']),False)
        add('denied',dict(watching,tool_choice='none'),dict(stopped,tool_choice='none'),False)
        if source=='python':
            assert 'max_tool_calls' not in watching and stopped['max_tool_calls'] is None
        else:
            assert watching['max_tool_calls']==stopped['max_tool_calls']==1
        if source!='python':
            add('skipped',watching,dict(stopped,output=[item,dict(unfinished,id='second')]))
        add('running',watching,dict(stopped,output=[dict(unfinished,status='in_progress',**(
            dict(queries=[]) if source=='file' else {}))]),False)
        if source!='python':
            add('searching',watching,dict(stopped,output=[dict(unfinished,status='searching')]),False)
            missing = deepcopy(unfinished)
            del missing['status']
            add('no-status',watching,dict(stopped,output=[missing]),False)
            failed = dict(unfinished,status='failed')
        else:
            add('undeclared',dict(watching,tools=[],tool_choice='auto'),
                dict(stopped,tools=[],tool_choice='auto'),False)
            pair = dict(stopped,output=[item,dict(unfinished,id='second')])
            add('admission',dict(watching,max_tool_calls=1),dict(pair,max_tool_calls=1),False)
            add('admitted',dict(watching,max_tool_calls=2),dict(pair,max_tool_calls=2))
            failed = dict(item,status='failed')
        for label,second in (('over-limit',item),('failed-after-limit',failed)):
            pair = dict(stopped,output=[item,dict(second,id='second')])
            if source=='python':
                add('unbounded-'+label,watching,pair)
            add(label,dict(watching,max_tool_calls=1),dict(pair,max_tool_calls=1),False)
        # A failed action carries its native outcome even when the enclosing call fails.
        failed_response = dict(stopped,status='failed',error=dict(code='server_error',message='failure'),
                               output=[failed])
        add('failed',watching,failed_response)
        add('denied-failure',dict(watching,tool_choice='none'),dict(failed_response,tool_choice='none'),False)
        limited = dict(stopped,usage=raw['usage'],status='incomplete',incomplete_details=dict(reason='max_output_tokens'))
        add('truncated',watching,limited)
        add('denied-truncation',dict(watching,tool_choice='none'),dict(limited,tool_choice='none'),False)
        if source=='file':
            changed = deepcopy(raw)
            changed['output'][1]['content'][0]['annotations'][0]['filename'] = 'unrelated.md'
            add('citation',default,changed,False)
            add('excess',default,dict(stopped,output=[dict(item,results=item['results']*2)]),False)
            add('undeclared',dict(default,tools=[],tool_choice='auto'),dict(raw,tools=[],tool_choice='auto'),False)
            add('foreign',default,dict(raw,tools=[dict(body['tools'][0],vector_store_ids=['vs_other'])]),False)
            records = [([], (FILES/'hidden.wire').read_bytes())]
            body = json.loads((FILES/'hidden.request.json').read_bytes())['request']
        elif source=='python':
            add('failure',default,dict(stopped,output=[dict(item,status='failed')]))
            add('bad-log',default,dict(stopped,output=[dict(item,outputs=[dict(type='logs',logs=730)])]),False)
            records = [([],read(PYTHON,'included-replay-default.wire')),
                       ([LOGS],read(PYTHON,'included-replay-included.wire'))]
        else:
            images = json.loads(read(WEB,'get-included.wire'))
            assert images['id']==rid
            images['background'] = True
            add('images',default,images,include=[IMAGES])
            add('images-requested',dict(default,include=[IMAGES]),raw)
            add('images-only',dict(default,include=[IMAGES]),images,False)
            mixed = deepcopy(raw)
            mixed['output'][0]['results'] = images['output'][0]['results']
            add('combined',default,mixed,include=[URLS,IMAGES])
            add('projected',dict(default,include=[URLS,IMAGES]),mixed,False)
            add('mixed-request',dict(default,include=[URLS,IMAGES]),raw)
            foreign = deepcopy(mixed)
            foreign['output'][0]['results'][0]['source_website_url'] = 'https://other.invalid/'
            add('foreign-image',default,foreign,False,include=[URLS,IMAGES])
            invalid = deepcopy(raw)
            invalid['output'][0]['action']['sources'][0]['type'] = 'other'
            add('bad-url',default,invalid,False)
            page = dict(item,action=dict(type='open_page',url=item['action']['sources'][0]['url']))
            add('page',default,dict(stopped,output=[page]))
            records = [([],read(WEB,'replay-default.wire')),([IMAGES],read(WEB,'replay-included.wire'))]
        for include,wire in records:
            stream = events(wire)
            saved = stream[-1]['response']
            rid = saved['id']
            add('selected' if include else 'redacted',dict(body,stream=True,background=True,include=include),
                saved,include=include,stream=stream)
    # The native cancellation stopped before the new child was published.
    source = 'program'
    archive = BASE/'serve-program-python-20261212'
    trace = json.loads(gzip.decompress((archive/'recovery-wire.json.gz').read_bytes()))
    cancelled = json.loads(trace['cancel'])
    assert cancelled==json.loads(trace['cancelled'])
    rid = cancelled['id']
    primary = json.loads(trace['stored'])
    run,child = primary['output'][:2]
    assert run['type']=='program' and child['id'].startswith('ci_p_')
    choice = dict(type='programmatic_tool_calling')
    tool = dict(type='code_interpreter',allowed_callers=['programmatic'],container=child['container_id'])
    code = "with open('/mnt/data/cancel-probe.txt','w') as f: f.write('uncommitted')\nprint(sum(i % 97 for i in range(8000000)))"
    js = 'const r=await tools.code_interpreter({code:'+json.dumps(code)+'}); text(r.logs);'
    original = dict(model='qwen3.8-flash-next',tools=[choice,tool],
                    input='Use one program invocation with the following exact JavaScript, then report its result.\n'+js,
                    tool_choice=choice,temperature=0,reasoning=dict(effort='none'),background=True,
                    max_tool_calls=2,max_output_tokens=650,store=True)
    assert cancelled['output'][0]['code']==js and cancelled['tools']==original['tools']
    add('native',original,cancelled)
    add('native',original,cancelled,include=[])

    # Preserve the actual program, child, continuation, logs and final text.
    # The workflow uses public tools only. No credential is replayed.
    trace = json.loads(gzip.decompress((archive/'execution-wire.json.gz').read_bytes()))
    resumed = events(trace['resume'].encode())[-1]['response']
    assert resumed['output'][0]==child and resumed['tool_choice']=='none'
    for name,packet,prior,selection in [('fresh',primary,'read the project record',choice),('resume',resumed,[run],'none')]:
        rid = packet['id']
        body = dict(original,input=prior,tool_choice=selection,max_output_tokens=550)
        raw = dict(packet,background=True,tools=body['tools'])
        add(name,body,raw)
        add(name,body,raw,include=[LOGS])
        partial = dict(child,status='incomplete',outputs=None)
        output = ([run] if name=='fresh' else [])+[partial]
        cut = dict(raw,status='cancelled',usage=None,completed_at=None,output=output)
        add(name+'-partial',body,cut)
        add(name+'-one',dict(body,max_tool_calls=1),dict(cut,max_tool_calls=1),False)
        add(name+'-box',body,dict(cut,output=output[:-1]+[dict(partial,container_id='cntr_other')]),False)
        denied = [choice,dict(tool,allowed_callers=['direct'])]
        add(name+'-denied',dict(body,tools=denied),dict(cut,tools=denied),False)
        if name=='resume':
            add('sealed',dict(body,tools=[]),dict(cut,tools=[]))
            add('opaque',dict(body,input='continue',previous_response_id=primary['id'],tools=denied),
                dict(cut,previous_response_id=primary['id'],tools=denied),False)
    return rows.items()
