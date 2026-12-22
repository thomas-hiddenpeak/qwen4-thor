"""Project revision answer and tool handoff across native default and override cases."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ANSWER = HERE.parent/'serve-program-choice-20261216/http.json.gz'
TOOL = HERE.parent/'serve-responses-business-20261109/business-01'
GOOD = ('original','nullable','override','preference')
DIFFERENT = ('service_tier','temperature','top_p','truncation','text.verbosity',
             'reasoning.context','reasoning.mode','reasoning.effort','reasoning.summary')
SOURCES = {'answer':18,'tool':30}


def snapshots(source):
    if source=='answer':
        archive = json.loads(gzip.decompress(ANSWER.read_bytes()))
        body = archive['answer']['request']
        wire = archive['answer']['body']
    else:
        body = json.loads((TOOL/'tool.request.json').read_bytes())['request']
        wire = (TOOL/'tool.wire').read_text()
    rows = [json.loads(x[6:]) for x in wire.splitlines() if x.startswith('data: {')]
    assert [r['sequence_number'] for r in rows]==list(range(SOURCES[source]))
    terminal = rows[-1]['response']
    if source=='answer':
        assert terminal==json.loads(archive['saved']['body'])
        assert terminal['output'][-1]['content'][0]['text']=='{"revision": 792}'
    else:
        assert terminal['output'][0]['name']=='read_project_record'
        for event in rows:
            if 'response' in event:
                assert 'tool_choice' not in event['response']
                event['response']['tool_choice'] = body['tool_choice']
    return body,rows


def wire(events):
    return ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in events)


def sample(source,rule):
    body,rows = snapshots(source)
    resources = [e['response'] for e in rows if 'response' in e]
    assert len(resources)==3
    if rule in ('preference','service_tier'):
        body.update(service_tier='priority')
    if rule in ('nullable','temperature','reasoning.effort'):
        body.update(temperature=None,top_p=None,truncation=None,reasoning=None,service_tier=None)
        body.setdefault('text',{})['verbosity'] = None
        for r in resources:
            r['temperature'] = 1
            r['reasoning']['effort'] = 'medium'
    if rule=='override':
        body.update(top_p=.5, truncation='auto', reasoning=dict(effort='none',mode='pro',
                                                               context='auto',generate_summary='concise'))
        body.setdefault('text',{})['verbosity'] = 'low'
        for r in resources:
            r.update(top_p=.5,truncation='auto')
            r['reasoning'].update(mode='pro',summary='concise')
            r['text']['verbosity']='low'
    if rule not in GOOD:
        name = rule.removeprefix('missing-')
        container,_,key = name.rpartition('.')
        obj = resources[-1][container] if container else resources[-1]
        changes = {'service_tier':'priority','temperature':0,'top_p':.5,'truncation':'auto',
                   'text.verbosity':'low','text.format':dict(type='json_object'),
                   'reasoning.context':'current_turn','reasoning.mode':'pro','reasoning.effort':'high',
                   'reasoning.summary':'detailed','instructions':'Different task'}
        if name!=rule:
            del obj[key]
        else:
            assert obj[key]!=changes[name]
            obj[key]=changes[name]
    return body,rows


LEGACY = ('legacy_omitted','legacy_null','legacy_empty','legacy_effort','legacy_budget')


def legacy_sample(source,rule):
    body,rows = snapshots(source)
    body['background'] = True
    del body['reasoning'],body['max_output_tokens']
    if rule=='legacy_null':
        body['reasoning']=None
    if rule=='legacy_empty':
        body['reasoning']=dict(effort=None)
    for event in rows:
        if 'response' in event:
            event['response']['background'] = True
            event['response']['reasoning']['effort'] = 'xhigh'
    rows[0]['response']['status']='queued'
    rows.insert(1,dict(deepcopy(rows[0]),type='response.queued'))
    for n,event in enumerate(rows):
        event['sequence_number']=n
    if rule=='legacy_effort':
        rows[-1]['response']['reasoning']['effort']='medium'
    if rule=='legacy_budget':
        rows[-1]['response']['max_output_tokens']+=1
    return body,rows


REFERENCED = ('legacy_ref','legacy_owner','legacy_store','legacy_version')


def reference_sample(source,rule):
    if source=='answer':
        body,rows = legacy_sample(source,'legacy_null')
        del body['model'],body['store']
        assert body['previous_response_id']
    else:
        path = HERE.parent/'serve-prompts-business-20261110/background-replay.wire'
        rows = [json.loads(s[6:]) for s in path.read_text().splitlines() if s.startswith('data: {')]
        assert [e['sequence_number'] for e in rows]==list(range(31))
        prompt = rows[0]['response']['prompt']
        assert prompt['version']=='1' and rows[-1]['response']['output'][0]['name']=='read_project_record'
        body = dict(prompt=dict(id=prompt['id']),background=True,reasoning=None,
                    stream=True,stream_options=dict(include_obfuscation=False))
        for event in rows:
            if 'response' in event:
                event['response']['reasoning']['effort']='xhigh'
    saved = rows[-1]['response']
    if rule=='legacy_owner':
        saved['metadata']={'wrong':'owner'}
    if rule=='legacy_store':
        saved['store']=False
    if rule=='legacy_version':
        saved['prompt']['version']='2'
    return body,rows


def cases():
    caps = {'responses':{'creation_receipt':dict(header='Idempotency-Key',requires_store=True,
        lookup_field='q4t_replay_only',lookup_value=True,recovery='retrieve_original_resource_or_stream',
        missing_receipt='stored_write_outcome_unknown')}}
    for source in SOURCES:
        extra = ('instructions','text.format') if source=='tool' else ()
        for rule in (*GOOD,*DIFFERENT,'missing-reasoning.summary','missing-service_tier','missing-top_p',*extra,*LEGACY,*REFERENCED):
            if rule in REFERENCED:
                if rule=='legacy_version' and source!='tool':
                    continue
                original,rows = reference_sample(source,rule)
            else:
                original,rows = legacy_sample(source,rule) if rule in LEGACY else sample(source,rule)
            saved = rows[-1]['response']
            for mode in ('direct','deliver','live','get','lookup','replay','suffix','keyed','keyed-json'):
                if rule in REFERENCED[1:] and mode not in ('direct','deliver'):
                    continue  # Dedicated GETs already bind these fields.
                body = deepcopy(original)
                if mode=='keyed-json':
                    del body['stream'],body['stream_options']
                prefix = wire(rows[:2])
                data = dict(body=body,id=saved['id'],source=source,mode=mode,valid=rule in (*GOOD,*LEGACY[:3],'legacy_ref'),
                    wire=prefix if mode=='lookup' else wire(rows[2:] if mode=='suffix' else rows),
                    saved=json.dumps(saved),capabilities=caps)
                if rule in (*LEGACY,*REFERENCED):
                    data.update(legacy=deepcopy(rows[0]['response']))
                if mode=='suffix':
                    data.update(prefix=prefix,after=1)
                routes = ['local'] if mode in ('direct','deliver','live') else ['ordinary','beta']
                for route in routes:
                    yield '/'.join((source,rule,mode,route)),dict(data,beta=route=='beta')
