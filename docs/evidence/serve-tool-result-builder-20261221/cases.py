"""Read original records. Never dispatch a tool, contact a server or read model files."""
from base64 import b64decode
from copy import deepcopy
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def record(name, file='observation'):
    with gzip.open(HERE.parent / name / (file + '.json.gz')) as f:
        return json.load(f)


def cases():
    result = {}

    def add(name, request, resource, outputs, *, ok=True, expected=None, confirmed=(), get=False, **more):
        assert name not in result
        if ok and expected is None:
            expected = []
            for row in resource['output']:
                call = row.get('call_id')
                if call in outputs:
                    item = dict(type=row['type'] + '_output', call_id=call, output=outputs[call])
                    if (row.get('caller') or {}).get('type') == 'program':
                        item['caller'] = row['caller']
                    expected.append(item)
        assert bool(expected) == ok
        result[name] = deepcopy(dict(request=request, resource=resource, results=outputs,
                                     expected=expected, confirmed=list(confirmed), get=get, **more))

    # Full stored JSON, then a reconstructed envelope around rev794's actual
    # tool item, declaration, usage, metadata, response ID and follow-up.
    src = record('serve-project-receipt-recovery-20261217')['after']['business']
    original = json.loads(src['requests'][1]['body'])
    full = json.loads(src['wire']['call-detail'])
    old = src['applications']['dispatch']['request']['body']['input']
    add('release-792', original, full, {old[0]['call_id']: old[0]['output']}, expected=old, get=True)
    recent = record('serve-project-typed-20261220')['result']
    rows = [r for a in recent['actions'] for r in a['rows']]
    _, call, _, _ = [r for r in rows if 'response' in r]
    req = recent['intent']['call']['body']
    assert {k for k in set(original) | set(req) if original.get(k) != req.get(k)} == {'metadata', 'tools'}
    reply = dict(full, **call['response'])
    reply.update(output=call['output'], tools=req['tools'])
    answer, = [r['body'] for r in rows if 'previous_response_id' in r.get('body', {})]
    assert answer['previous_response_id'] == reply['id']
    value, = answer['input']
    key = value['call_id']
    add('release-794', req, reply, {key:value['output']}, expected=[value], get=True)
    add('release-whitespace', req, reply, {key:' { "publication_revision" : 794.0 } '}, get=True)
    for label, invalid in [('wrong-type','"794"'), ('null','null'), ('bool','true'),
                           ('rounding','794.00000000000000001'), ('object','{}'),
                           ('duplicate','0, "publication_revision":794'), ('trailing','794}{}')]:
        add('release-' + label, req, reply, {key:'{"publication_revision":' + invalid + '}'}, ok=False, get=True)
    add('item-id', req, reply, {call['output'][0]['id']:value['output']}, ok=False, get=True)
    add('different-id', req, reply, {key:value['output']}, ok=False, get=True, expected_id='resp_different')
    spoof = deepcopy(reply)
    spoof['tools'][0].pop('output_schema')
    add('missing-echo', req, spoof, {key:value['output']}, ok=False, get=True)

    src = record('serve-invocation-type-20261217')['after']['business']
    requests = {r['name']:r for r in src['requests']}
    request = requests['invoke']['body']
    assert requests['create']['body'] == {} and src['conversation'] == request['conversation']
    labels = [row['name'] for row in src['requests']]
    assert labels.index('create') + 1 == labels.index('invoke')
    assert requests['repair']['status'] == 200 and requests['bad']['status'] == 400
    assert src['reads'] == 1
    call = src['call']
    # Only the call item is archived for this run. Supply matching request
    # echoes explicitly, without claiming this is the original GET.
    rid = call['call_id'][5:-2]
    reply = dict(full, id=rid, output=[call], background=False, metadata={}, instructions=None,
                 conversation=dict(id=request['conversation']))
    for field in ('tools','tool_choice','max_output_tokens','model','parallel_tool_calls','temperature','reasoning'):
        reply[field] = request[field]
    for label in ('bad','repair'):
        item, = requests[label]['body']['items']
        add('record-' + label, request, reply, {item['call_id']:item['output']}, ok=label=='repair',
            expected=[item] if label=='repair' else None, conversation=request['conversation'],
            history=dict(inherited=dict(conversation=request['conversation'], items=[])))

    media = record('serve-tool-video-20261220', 'device')['messages']
    saved = json.loads(media['before'][1])['data']
    catalog, msg, left, right = saved
    req = dict(input=[catalog, msg], tools=[])
    reply = dict(id='resp_video', object='response', status='completed', output=[left, right])
    for name in ('partial','wrong','interrupted'):
        items = json.loads(b64decode(media[name][0]))['input']
        add('media-' + name, req, reply, {v['call_id']:v['output'] for v in items},
            ok=name=='interrupted', expected=items[::-1] if name=='interrupted' else None)
    good = {v['call_id']:v['output'] for v in items}
    for label, value in [('unresolved', [dict(type='input_video_frames')]), ('no-source',[dict(type='input_file')]),
                         ('ambiguous',[dict(type='input_image',detail='auto',file_id='file_a',image_url='https://example.org')]),
                         ('extra',[dict(type='input_text',text='ok',extra=True)])]:
        add('media-' + label, req, reply, dict(good, cvideo=value), ok=False)
    add('media-typed-array', req, reply, dict(good, cversion=[dict(type='input_text',text='794'),
        dict(type='input_image',detail='auto',file_id='file_img')]))

    fn = dict(type='function',name='read',output_schema=dict(type='integer'))
    eager = dict(type='namespace',name='docs',tools=[dict(fn,output_schema=dict(type='boolean'))])
    custom = dict(type='custom',name='read', **{'async':True})
    req = dict(tools=[fn,eager], input=[dict(type='additional_tools',role='developer',tools=[custom])])
    left = dict(type='custom_tool_call',name='read',id='custom',call_id='custom1',input='hello',**{'async':True})
    right = dict(type='function_call',name='read',namespace='docs',id='func',call_id='func1',arguments='{}')
    reply = dict(id='resp_test',object='response',status='completed',output=[left,right])
    good = dict(func1='true',custom1='not JSON')
    add('replaced',req,reply,good)
    add('await-async',req,reply,dict(func1='true'))
    add('later-async',req,reply,dict(custom1='ready'),confirmed=['func1'])
    add('already-sent',req,reply,good,ok=False,confirmed=['func1'])
    add('unknown-ack',req,reply,good,ok=False,confirmed=['absent'])
    add('missing-sync',req,reply,dict(custom1='ready'),ok=False)
    add('wrong-slot',req,reply,dict(good,func1='1'),ok=False)
    add('failed-turn',req,dict(reply,status='incomplete'),good,ok=False)
    refusal = dict(type='message',role='assistant',id='m',status='completed',
                   content=[dict(type='refusal',refusal='declined')])
    add('refusal',req,dict(reply,output=[refusal]),good,ok=False)
    child = dict(right,caller=dict(type='program',caller_id='parent'))
    program = dict(type='program',id='p',call_id='parent',code='text(42)',fingerprint='sealed')
    eager['tools'][0]['allowed_callers'] = ['programmatic']
    req = dict(input='go', tools=[dict(type='programmatic_tool_calling'),eager])
    reply = dict(reply,output=[program,child])
    add('program',req,reply,dict(func1='true'))
    add('program-type',req,reply,dict(func1='0'),ok=False)
    add('old-program',dict(req,input=[program]),dict(reply,output=[child]),dict(func1='true'),ok=False)
    add('closed-program',req,dict(reply,output=[program,child,
        dict(type='program_output',id='done',call_id='parent',status='completed',result='ok')]),
        dict(func1='true'),ok=False)
    return result
