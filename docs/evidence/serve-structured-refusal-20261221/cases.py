"""Replay the program lookup, then vary only documented fields for refusal controls."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

SOURCE = Path('docs/evidence/serve-program-choice-20261216/http.json.gz')


def part_events(message, index):
    owner = {k:message[k] for k in ('agent',) if k in message}
    item = dict(owner, output_index=index)
    yield dict(item,type='response.output_item.added',item=dict(message,content=[],status='in_progress'))
    for n, part in enumerate(message['content']):
        common = dict(item,item_id=message['id'],content_index=n)
        text = part['type']=='output_text'
        key = 'text' if text else 'refusal'
        prefix = 'response.'+part['type']
        extra = dict(logprobs=[]) if text else {}
        yield dict(common,type='response.content_part.added',part=dict(part,**{key:''}))
        if part[key]:
            yield dict(common,type=prefix+'.delta',delta=part[key],**extra)
        yield dict(common,type=prefix+'.done',**{key:part[key]},**extra)
        yield dict(common,type='response.content_part.done',part=part)
    yield dict(item,type='response.output_item.done',item=message)


def wire(flow, start):
    return ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(
        dict(e,sequence_number=n))+'\r\n\r\n' for n,e in enumerate(flow,start))


def fixtures():
    archive = json.loads(gzip.decompress(SOURCE.read_bytes()))
    recording = archive['answer']
    native = [json.loads(s[6:]) for s in recording['body'].splitlines() if s.startswith('data: {')]
    final = native[-1]['response']
    assert len(native)==18 and final==json.loads(archive['saved']['body'])
    program, message = final['output']
    answer, = message['content']
    assert program['type']=='program_output' and answer['text']=='{"revision": 792}'
    note = dict(message,id='msg_note',phase='commentary')
    refuse = dict(type='refusal',refusal='Declined')
    denied = dict(note,content=[refuse])
    progress = dict(note,content=[dict(answer,text='Reading')])
    last = dict(message, phase='final_answer')
    rows = {}

    def add(name, messages, *, as_object=False, replace=False, status='completed'):
        body = deepcopy(recording['request'])
        flow = deepcopy(native)
        if messages:
            flow = flow[:4]+[frame for i,m in enumerate(messages,1)
                             for frame in part_events(m,i)]+flow[-1:]
            flow[-1]['response']['output'] = [program,*messages]
        if as_object:
            body['text']['format'] = dict(type='json_object')
            for e in flow:
                if 'response' in e:
                    e['response']['text']['format'] = body['text']['format']
        reply = flow[-1]['response']
        if replace:
            reply['output'][1] = progress
        if status!='completed':
            flow[-1]['type'] = 'response.'+status
            reply.update(status=status,completed_at=None)
            if status=='incomplete':
                reply['incomplete_details'] = dict(reason='max_output_tokens')
            else:
                reply['error'] = dict(code='server_error',message='unavailable')
        for mode in ('get','stream','numeric','lookup','key-json','key-stream'):
            if replace and mode in ('numeric','get','key-json'):
                continue
            cut = len(flow)-2 if mode=='numeric' else 0
            payload = wire(flow[cut:-1] if mode=='lookup' else flow[cut:],cut)
            if name=='original' and mode in ('stream','key-stream'):
                payload = recording['body']
            sent = body
            if mode=='key-json':
                sent = dict(body,stream=False)
                sent.pop('stream_options',None)
            for beta in (False,True):
                key = name+'/'+mode+('-beta' if beta else '')
                rows[key] = dict(body=sent,rid=reply['id'],saved=json.dumps(reply),
                    mode=mode,beta=beta,after=cut-1 if cut else None,
                    wire=payload,last=len(flow)-1,calls=[])

    add('original',None)
    add('progress',[progress,last])
    add('child',[dict(denied,agent=dict(agent_name='reader')),last])
    add('final-refusal',[progress,dict(last,content=[refuse])])
    add('root',[denied,last])
    add('explicit-root',[dict(denied,agent=dict(agent_name='root')),message])
    add('empty',[dict(denied,content=[dict(refuse,refusal='')]),last])
    add('mixed',[dict(denied,content=progress['content']+[refuse]),last])
    add('json-object',[denied,dict(message,phase=None)],as_object=True)
    add('removed',[denied,last],replace=True)
    add('bad-schema',[denied,dict(last,content=[dict(answer,text='{"revision":"792"}')])])
    add('failed',[denied,last],status='failed')
    add('incomplete',[denied,last],status='incomplete')
    return rows
