"""Change only call policy, with the same native application answer and response ID."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p/'docs/evidence').is_dir())
PRIOR = ROOT/'docs/evidence/serve-program-choice-20261216'
sys.path.insert(0, str(PRIOR))
import business
import choice_cases


def encode(events):
    return ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in events)


def matrix():
    wire = json.loads(gzip.decompress((PRIOR/'http.json.gz').read_bytes()))
    first = json.loads(wire['dispatch']['body'])
    frames = business.events(wire['answer']['body'])
    follow = wire['answer']['request']
    saved = json.loads(wire['saved']['body'])
    assert len(frames)==18 and frames[-1]['response']==saved
    rows = {}

    def add(name, mode, req, res, ok, events=(), start=None, initial=None, position=None):
        if mode=='resume':
            assert start==1 and len(events)>0
        if position is None and mode!='stored':
            position = events[-1]['sequence_number'] if ok and mode!='lookup' else max(1,start or 0)
        rows[name]=dict(id=res['id'],request=req,raw=json.dumps(res),stream=encode(events),
            initial=initial,prefix=encode(frames[:2]) if initial else None,mode=mode,
            valid=ok,start=start,checkpoint=position)

    for name,key,value in [('control','tool_choice',business.CHOICE),('widen','tool_choice','auto'),
             ('replace','tool_choice',dict(type='file_search')),('extra','tool_choice',dict(business.CHOICE,name='read_release')),
             ('missing','tool_choice',None),('parallel','parallel_tool_calls',True),
             ('parallel-missing','parallel_tool_calls',None),('limit','max_tool_calls',2),('limit-missing','max_tool_calls',None)]:
        ok = name=='control'
        start, end, stream = deepcopy((first,saved,frames))
        for r in (start,end,stream[-1]['response']):
            if value is None:
                del r[key]
            else:
                r[key] = value
        add('stored-'+name,'stored',wire['dispatch']['request'],start,ok)
        add('stream-'+name,'stream',follow,end,ok,stream)
        add('suffix-'+name,'stream',follow,end,ok,stream[-1:],16)
        add('lookup-'+name,'lookup',follow,end,ok,frames[:2])
    for n in (0,1):
        for key,value in [('tool_choice','auto'),('parallel_tool_calls',True),('max_tool_calls',2)]:
            e=deepcopy(frames)
            e[n]['response'][key]=value
            add('progress-'+str(n)+'-'+key,'stream',follow,saved,False,e)
            rows['progress-'+str(n)+'-'+key]['checkpoint'] = None if n==0 else 0

    # New request and new receipt agree. Only a cursor that kept the old policy can detect this.
    for name in ('same','order','selector','remove','parallel','max','callers','schema','name','drop-tools'):
        req,events=deepcopy((follow,frames))
        fn=req['tools'][1]
        if name=='order':
            req['tools'][1]=dict(reversed(list(fn.items())))
        if name=='callers':fn['allowed_callers']=['direct']
        if name=='schema':fn['parameters']['additionalProperties']=True
        if name=='name':fn['name']='read_new'
        if name=='drop-tools':del req['tools']
        if name=='remove':del req['tool_choice']
        if name=='selector':req['tool_choice']='auto'
        if name=='parallel':req['parallel_tool_calls']=True
        if name=='max':req['max_tool_calls']=2
        end=events[-1]['response']
        for key in ('tool_choice','max_tool_calls','parallel_tool_calls','tools'):
            if key in req:end[key]=req[key]
        add('resume-'+name,'resume',req,end,name in ('same','order'),events[2:],1,follow)
    # Consequence of a relaxed request after a real stop at the last progress event.
    case=choice_cases.cases()['auto-full']
    events=business.events(case['wire'])
    assert events[-1]['response']['output'][-1]['type']=='function_call'
    add('resume-release-direct','resume',case['request'],events[-1]['response'],False,events[2:],1,follow)
    return rows
