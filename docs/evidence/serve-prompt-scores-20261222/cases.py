"""Replay native responses with independently retained prompt score settings."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
P = HERE.parent/'serve-prompts-business-20261110'
Q = HERE.parent/'serve-responses-business-20261109/business-01'
PROJECT = HERE.parent/'serve-program-choice-20261216/http.json.gz'
SELECT = ['message.output_text.logprobs']
BASE = ('inherited','explicit','wrong-top','wrong-version')
SCORES = ('include-only','hidden','cleared','unexpected','missing','excess')


def samples(source):
    if source=='answer':
        data = json.loads(gzip.decompress(PROJECT.read_bytes()))
        body = data['answer']['request']
        stream = data['answer']['body']
    elif source=='scores':
        body = json.loads((Q/'probabilities.request.json').read_bytes())['request']
        assert body.pop('top_logprobs')==2 and body.pop('include')==SELECT
        body.update(stream=True,stream_options=dict(include_obfuscation=False))
        stream = (Q/'probabilities-replay.wire').read_text()
    else:
        stream = (P/'background-replay.wire').read_text()
        body = dict(stream=True,background=True,stream_options=dict(include_obfuscation=False))
    events = [json.loads(s[6:]) for s in stream.splitlines() if s.startswith('data: {')]
    assert [e['sequence_number'] for e in events]==list(range(dict(answer=18,tool=31,scores=10)[source]))
    saved = events[-1]['response']
    if source=='answer':
        assert saved == json.loads(data['saved']['body'])
        assert saved['output'][-1]['content'][0]['text']=='{"revision": 792}'
    elif source=='scores':
        assert saved==json.loads((Q/'probabilities.wire').read_bytes())
        assert saved['output'][0]['content'][0]['text']=='42'
    else:
        assert saved['output'][0]['name']=='read_project_record'
    return body,events


def edit(value,hide,zero):
    if isinstance(value,list):
        for v in value:
            edit(v,hide,zero)
    elif isinstance(value,dict):
        for k,v in value.items():
            if k=='logprobs' and hide:
                value[k]=[]
            elif k=='top_logprobs' and zero and isinstance(v,list):
                value[k]=[]
            else:
                edit(v,hide,zero)


def sample(source,rule):
    body,events = samples(source)
    ref = events[-1]['response'].get('prompt') or dict(id='prompt_probability_fixture',version='1')
    body['prompt'] = dict(id=ref['id'])
    defaults = dict(top_logprobs=2,include=SELECT)
    version = dict(ref,object='prompt.version',definition=dict(request=defaults))
    count = 2
    if rule=='explicit':
        body.update(top_logprobs=2,include=SELECT)
        defaults.update(top_logprobs=1,include=[])
    elif rule in ('include-only','missing','unexpected','cleared'):
        count=0
        body['top_logprobs']=None
        if rule in ('unexpected','cleared'):
            body['include']=None
    elif rule=='excess':
        defaults['top_logprobs']=count=1
    if source=='answer' and rule!='inherited':
        body.update(top_logprobs=None,include=None)
        defaults.update(top_logprobs=2,include=SELECT)
        count=0
    for event in events:
        if 'response' in event:
            snap=event['response']
            snap.update(prompt=deepcopy(ref),top_logprobs=count)
            if source=='scores':
                assert 'tool_choice' not in snap
                snap['tool_choice']='auto'
    saved = events[-1]['response']
    if rule=='wrong-version':
        saved['prompt']['version']='2'
    if rule=='wrong-top':
        saved['top_logprobs']=0 if count else 2
    edit(events,rule in ('cleared','missing','hidden'),count==0)
    return body,version,events


def wire(events):
    return ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in events)


def cases():
    caps = {'responses':{'creation_receipt':dict(header='Idempotency-Key',requires_store=True,
        lookup_field='q4t_replay_only',lookup_value=True,recovery='retrieve_original_resource_or_stream',
        missing_receipt='stored_write_outcome_unknown')}}
    for source in ('answer','scores','tool'):
        for rule in (BASE+SCORES if source=='scores' else BASE):
            original,version,events = sample(source,rule)
            for mode in ('direct','deliver','live','get','lookup','replay','suffix','keyed','keyed-json'):
                get = mode in ('get','lookup','replay','suffix')
                if (rule=='hidden' or source=='answer' and rule=='inherited') and not get:
                    continue
                body = deepcopy(original)
                if mode=='keyed-json':
                    del body['stream'],body['stream_options']
                valid = rule in ('inherited','explicit','include-only','hidden','cleared')
                prefix = wire(events[:2])
                item = dict(source=source,mode=mode,body=body,id=events[-1]['response']['id'],
                    version=version,valid=valid,saved=json.dumps(events[-1]['response']),
                    wire=prefix if mode=='lookup' else wire(events[2:] if mode=='suffix' else events),
                    capabilities=caps)
                if mode=='suffix':
                    item.update(prefix=prefix,after=1)
                if source=='answer' and rule=='inherited':
                    item.update(include=[])
                if get and source=='scores':
                    item.update(include=[] if rule=='hidden' else SELECT)
                routes = ['ordinary','beta'] if get or mode.startswith('keyed') else ['local']
                for route in routes:
                    yield '/'.join((source,rule,mode,route)),dict(item,beta=route=='beta')
