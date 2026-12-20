"""Raw Chat client controls. Only the JSON envelope and 409 are from the archive."""
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path

from options import bodies

HERE = Path(__file__).resolve().parent
spec = spec_from_file_location('archive', HERE.parent/'serve-chat-receipt-client-20261217/cases.py')
archive = module_from_spec(spec)
spec.loader.exec_module(archive)
TEXT = '原样\n<think>literal</think><tool_call>\n<function=get_record>\n</function>\n</tool_call><refusal>no</refusal>。'
PREFIX = '原样\n<think>'
END = 'data: [DONE]\n\n'
SOURCES = ('prompt-0', 'prompt-3', 'unparsed-0', 'unparsed-8')


def split_probes():
    inputs = dict(bodies())
    for source in SOURCES:
        for length in (False, True):
            for i in range(len(TEXT)+1):
                yield dict(request=inputs[source], prefix='raw', length=length,
                           chunks=[TEXT[:i], TEXT[i:]])


def event(obj):
    return 'data: '+json.dumps(obj, ensure_ascii=False)+'\n\n'


def fixtures(native):
    sample = archive.cases()
    saved = {r['name']:r for r in sample['rows']}
    envelope = json.loads(saved['json-0']['raw'])
    cid = envelope['id']
    tag = 'a'*32
    post, get, inputs = {}, {}, dict(bodies())
    base = dict(id=cid, tag=tag, key='receipt-python', mime='application/json')

    # No generation here. A valid request reaches the transport exactly once,
    # where either a missing receipt or an unconfigured backend is returned.
    for name, body in inputs.items():
        reply = native[name]
        code = reply.get('response',{}).get('error',{}).get('code')
        assert reply['accepted'] or code in ('audio_output_backend_unavailable','invalid_request')
        backend = code=='audio_output_backend_unavailable'
        post[name] = dict(base, mode='lookup', request=body, status=503 if backend else 409,
                          wire=json.dumps(reply['response']) if backend else saved['missing']['raw'],
                          verdict='backend' if backend else 'missing' if reply['accepted'] else 'reject')

    frame = {k:envelope[k] for k in ('id','created','model','service_tier')}
    frame.update(object='chat.completion.chunk')
    def chunk(delta, finish=None):
        return event(dict(frame, choices=[dict(index=0,delta=delta,finish_reason=finish,logprobs=None)]))
    start = chunk(dict(role='assistant'))
    end = event(dict(frame, choices=[],usage=envelope['usage']))+END
    msg_id = 'chatmsg_'+sha256(f'{cid}:0'.encode()).hexdigest()
    call = dict(id='call_1', type='function', function=dict(name='get_record',arguments='{}'))
    changes = dict(stop=dict(content=TEXT), length=dict(content=TEXT),
                   reasoning=dict(content=TEXT,reasoning='secret'),
                   alias=dict(content=TEXT,reasoning_content='secret'),
                   refusal=dict(content=None,refusal='refused'),
                   tool=dict(content=None,tool_calls=[call]))
    for source in SOURCES:
        body = inputs[source]
        user = body['messages'][0] if 'messages' in body else dict(role='user',content=body['prompt'])
        page = json.dumps(dict(object='list', data=[dict(user, id=msg_id, name=None, content_parts=None)],
                              has_more=False, first_id=msg_id,last_id=msg_id))
        for label, fields in changes.items():
            name = source+'-'+label
            message = dict(role='assistant',**fields)
            finish = dict(tool='tool_calls',length='length').get(label,'stop')
            wire = json.dumps(dict(envelope,choices=[dict(index=0,message=message,finish_reason=finish,logprobs=None)]))
            valid = label in ('stop','length')
            verdict = 'ok' if valid else 'mixed'
            get[name] = dict(id=cid,tag=tag,size=2,expected=tag,finish=finish,request=body,
                             wire=[wire,page],stored=[user],verdict=verdict)
            if label=='stop':
                get[name+'-wrong'] = dict(get[name],wire=[wire,page.replace('revision','date')],verdict='changed')
                if 'prompt' in body:
                    get[name+'-parsed'] = dict(get[name],request=dict(body,parse_response=True),verdict='parsed')
            if valid:
                parts = chunk(dict(content=PREFIX))+chunk(dict(content=TEXT[len(PREFIX):]))
            elif label=='tool':
                parts = chunk(dict(tool_calls=[dict(call,index=0)]))
            else:
                parts = chunk({k:v for k,v in fields.items() if v is not None})
            sse = start+parts+chunk({},finish)+end
            for mode in ('plain','create','lookup'):
                key = name+'-'+mode
                row = dict(base, mode=mode, status=200, finish=finish, request=dict(body,stream=False),
                           wire=wire, verdict=verdict)
                post[key+'-json'] = row
                stream = dict(row, mime='text/event-stream', wire=sse,
                              request=dict(body,stream=True,stream_options=dict(include_usage=True)))
                if valid and mode=='lookup':
                    stream['prefix'] = start+chunk(dict(content=PREFIX))
                    post[key+'-different'] = dict(stream, prefix=start+chunk(dict(content='改')),verdict='changed')
                post[key+'-sse'] = stream
                if valid:
                    post[key+'-truncated'] = dict(stream,wire=sse[:-len(END)],verdict='truncated')
    return sample['caps'], post, get
