"""Loss after the original POST. Derive all local and reply changes separately."""
from base64 import b64decode
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILDER = ROOT / 'serve-tool-result-builder-20261221'


def cases():
    saved = runpy.run_path(str(BUILDER/'cases.py'))
    original = saved['cases']()
    record = saved['record']
    caps = runpy.run_path(str(ROOT/'serve-tool-wire-decimal-20261221/cases.py'))['fixture']()['capabilities']
    replies = {}
    def add(name, parent, body, reply, mode, expected, **options):
        assert name not in replies
        row = dict(source=parent,body=body,reply=reply,mode=mode,expected=expected,**options)
        replies[name] = {k:deepcopy(v) for k,v in row.items()}

    # A reconstructed JSON follow-up with the recorded parent, answer,
    # metadata and token counts. Keep the true stream request for GET.
    release = original['release-794']
    item = record('serve-project-typed-20261220')['result']
    actions = [r for a in item['actions'] for r in a['rows']]
    body, = [r['body'] for r in actions if 'previous_response_id' in r.get('body',{})]
    assert body['input']==release['expected']
    queued = item['answer_event']['response']
    final, = [r for r in actions if r.get('response',{}).get('id')==queued['id']
              and r['response']['status']=='completed']
    stored = dict(queued,**final['response'],output=final['output'])
    required = dict(publication_revision=794)
    assert json.loads(stored['output'][0]['content'][0]['text'])==required
    for mode in ('get','key'):
        req = body if mode=='get' else {k:v for k,v in body.items() if k not in ('stream','stream_options')}
        fields = dict(rid=stored['id'],answer=required,first='event: response.created\r\ndata: '+json.dumps(item['answer_event'])+'\r\n\r\n')
        add('release/'+mode,release,req,stored,mode,'answer',**fields)
        add('release/'+mode+'-pending',release,req,queued,mode,'pending',**fields)
        for key, value in [('previous_response_id','resp_other'),('metadata',{}),('id','resp_other')]:
            add('release/'+mode+'-'+key,release,req,dict(stored,**{key:value}),mode,'protocol',**fields)
        bad = deepcopy(stored)
        bad['output'][0]['content'][0]['text']='{"publication_revision":"794"}'
        add('release/'+mode+'-wrong-type',release,req,bad,mode,'protocol',**fields)
        wrong = deepcopy(stored)
        wrong['output'][0]['content'][0]['text']='{"publication_revision":795}'
        add('release/'+mode+'-wrong-value',release,req,wrong,mode,'quality',**fields)

    # Conversation selected by the actual video write. Its two entries were
    # submitted in reverse order. The calling resource is a local projection.
    wire = record('serve-tool-video-20261220','device')['messages']
    video = deepcopy(original['media-interrupted'])
    req = json.loads(b64decode(wire['interrupted'][0]))
    owner = req['conversation']
    video['request']['conversation']=owner
    video['resource']['conversation']=dict(id=owner)
    video['history']=dict(inherited=dict(conversation=owner,items=[]))
    assert req['input']==video['expected'][::-1]
    result = json.loads(wire['full'][1])
    assert result['conversation']['id']==owner
    first, tail = wire['interrupted'][1],wire['resumed'][1]
    assert first.endswith('\r\n\r\n') and 'response.created' in first
    fields = dict(rid=result['id'],answer=dict(rev=794,start='red',end='blue'),first=first)
    for mode,reply in [('get',result),('key',first+tail),('resume',tail)]:
        add('video/'+mode,video,req,reply,mode,'answer',**fields)
        if mode=='get':
            edited = dict(result,conversation=dict(id='conv_unrelated'))
        else:
            pos = reply.rindex(owner)
            edited = reply[:pos]+'conv_unrelated'+reply[pos+len(owner):]
            add('video/'+mode+'-short',video,req,reply[:reply.rindex('event: response.completed')],
                mode,'protocol',**fields)
        add('video/'+mode+'-parent',video,req,edited,mode,'protocol',**fields)

    def page(rows):
        return dict(object='list',first_id=rows[0]['id'],last_id=rows[-1]['id'],data=rows,has_more=False)

    history = json.loads(wire['page'][1])['data']
    assert [dict(type=r['type'],call_id=r['call_id'],output=r['output']) for r in history[4:6]]==req['input']
    add('append/video',video,dict(items=req['input']),page(history[4:6]),'append','receipt',owner=owner)

    # The archived document run retained the returned item ID and the
    # actual original and lookup bodies, but not the entire append page.
    doc = record('serve-invocation-type-20261217')['after']['business']
    jobs = {r['name']:r for r in doc['requests']}
    body = jobs['repair']['body']
    assert jobs['replay']['body']==dict(body,q4t_replay_only=True)
    assert jobs['repair']['status']==jobs['replay']['status']==200
    assert jobs['repair']['path']==jobs['replay']['path']=='/v1/conversations/'+doc['conversation']+'/items'
    entry = dict(body['items'][0],id=doc['receipt'],status='completed')
    add('append/docs',original['record-repair'],body,page([entry]),'append','receipt',owner=doc['conversation'])

    # Program child, async remainder and same-name direct calls. These
    # append pages are synthetic projections of approved tool-only writes.
    for name in ('program','later-async','parallel'):
        source = deepcopy(original['release-794' if name=='parallel' else name])
        owner = 'conv_'+name
        if name=='parallel':
            fn = dict(type='function',name='read',output_schema=dict(type='integer'))
            calls = [dict(type='function_call',id='f'+i,name='read',call_id='call'+i,arguments='{}') for i in '12']
            source = dict(request=dict(input='go',tools=[fn]),results=dict(call1='12',call2='34'),
                          resource=dict(id='resp_both',object='response',status='completed',output=calls),
                          expected=[dict(type='function_call_output',call_id='call'+i,output=t)
                                    for i,t in [('1','12'),('2','34')]],confirmed=[])
        source['request']['conversation']=owner
        source['resource']['conversation']=dict(id=owner)
        source['history']=dict(inherited=dict(conversation=owner,items=[]))
        rows = source['expected'][::-1]
        projected = [dict(row,id='item_'+str(i),**(dict(status='completed') if row['type']=='function_call_output'
                                                 else {})) for i,row in enumerate(rows)]
        add('append/'+name,source,dict(items=rows),page(projected),'append','receipt',owner=owner)

    for name in ('append/docs','append/program','append/parallel','append/video','append/later-async'):
        case = replies[name]
        for field,value in [('call_id','wrong'),('output','changed'),('type','custom_tool_call_output'
                            if name!='append/later-async' else 'function_call_output')]:
            bad = deepcopy(case)
            bad['reply']['data'][0][field]=value
            replies[name+'-reply-'+field] = dict(bad,expected='protocol')
        if name=='append/program':
            bad = deepcopy(case)
            bad['reply']['data'][0]['caller']['caller_id']='other'
            replies[name+'-reply-caller']=dict(bad,expected='protocol')

    # Local record damage occurs AFTER delivery, before attempting lookup.
    for key in ('video/key','release/key','append/docs','append/program','append/parallel',
                'append/video','append/later-async'):
        case = replies[key]
        for reason in ('idempotency_key_conflict','stored_write_outcome_unknown'):
            replies[key+'/'+reason]=dict(case,expected=reason,reply=dict(
                error=dict(type='invalid_request_error',param=None,code=reason,message='reconcile')),status=409)
        field = 'items' if case['mode']=='append' else 'input'
        submitted = case['body']
        for tag in ('missing','duplicate','id','value','kind','owner'):
            changed = deepcopy(submitted)
            rows = changed[field]
            first = rows[0]
            if tag=='missing':
                rows.pop()
            elif tag=='duplicate':
                rows.append(deepcopy(first))
            elif tag=='value':
                first['output']='wrong'
            elif tag=='id':
                first['call_id']='other'
            elif tag=='kind':
                first['type']='custom_tool_call_output' if first['type']=='function_call_output' else 'function_call_output'
            elif field=='input':
                if 'conversation' in changed:
                    changed['conversation']='conv_other'
                else:
                    changed['previous_response_id']='resp_other'
            else:
                replies[key+'/local-'+tag]=dict(case,local_owner='conv_other',expected='local')
                continue
            replies[key+'/local-'+tag]=dict(case,changed=changed,expected='local')
        if key=='append/program':
            bad = deepcopy(submitted)
            bad[field][0]['caller']['caller_id']='other'
            replies[key+'/local-caller']=dict(case,changed=bad,expected='local')
        if len(submitted[field])==2:
            bad = deepcopy(submitted)
            left,right = bad[field]
            left['call_id'],right['call_id']=right['call_id'],left['call_id']
            replies[key+'/local-swap']=dict(case,changed=bad,expected='local')

    return dict(rows=replies,capabilities=dict(responses=dict(creation_receipt=caps['responses']['creation_receipt']),
                                              application_state=caps['application_state']))
