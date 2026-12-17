"""The encoded and disconnected cases are synthetic. Positive and stale bodies come from Thor."""
from pathlib import Path
import gzip,json

base=Path(__file__).resolve().parent.parent
def read(folder,name):
    with gzip.open(base/folder/(name+'.json.gz')) as src:return json.load(src)
history='serve-chat-history-guard-20261217'
creation='serve-chat-creation-history-20261217'
def writes(old):
    wire=read(history,'wire')
    records={r['name']:r for r in read(history,'requests')}
    target=records['lookup-a']['path']
    assert target==records['stale-lookup']['path']
    body=json.loads(wire['edit-a.request'])
    assert dict(body,q4t_replay_only=True)==json.loads(wire['lookup-a.request'])
    assert json.loads(wire['stale-lookup.request'])==json.loads(wire['lookup-a.request'])
    reply=json.loads(wire['lookup-a.wire'])
    stale=json.loads(wire['stale-lookup.wire'])
    rows=[]
    def add(name,path,status,response,expect,guarded=True):
        send=not old or not guarded
        rows.append(dict(name=name,path=path,body=body,key='key-a',status=status,reply=response,
                         send=send,expect=expect if send else 'protocol'))
    add('lookup',target,200,reply,'ok')
    add('stale',target,409,stale,'stored_chat_history_changed')
    add('lost',target,0,None,'disconnect')
    add('other-id',target,200,dict(reply,id='other'),'protocol')
    add('other-metadata',target,200,dict(reply,metadata=None),'protocol')
    tag=target.split('=')[1]
    encoded=target.split('?')[0]+'?%714t_history_id=%'+format(ord(tag[0]),'02x')+tag[1:]
    add('escaped',encoded,200,reply,'ok')
    add('legacy',target.partition('?')[0],200,reply,'ok',False)
    return dict(capabilities=json.loads(read(creation,'wire')['capabilities.wire']),rows=rows)

def framing():
    wire=read(creation,'wire')
    records={r['name']:r for r in read(creation,'requests')}
    return [dict(name=name+':'+str(delta),wire=wire[name+'.wire'],method=records[name]['method'],
                 media=records[name]['media'],delta=delta,
                 input=dict(json.loads(wire[src+'.request']),cancel_token='a'*64))
            for name,src in (('transient','transient'),('create-d','create-d'),('detail-b','create-b'))
            for delta in (-1,0,1)]
