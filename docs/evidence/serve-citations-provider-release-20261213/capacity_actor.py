"""Retrieve a real publication with Assistants file_search, then read its citation by ID."""
from contextlib import closing
import gzip
import hashlib
from http.client import HTTPConnection, HTTPSConnection
import json
from pathlib import Path
import re
import secrets
import ssl
import time

SOURCE = Path(__file__).resolve().parents[1]/'serve-python-runtime-release-20261212/issued.json'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def events(wire):
    blocks = wire.replace('\r\n', '\n').strip().split('\n\n')
    pairs = []
    for block in blocks:
        fields = [line for line in block.splitlines() if not line.startswith(':')]
        if not fields:
            continue
        name, payload = fields
        assert name.startswith('event: ') and payload.startswith('data: ')
        pairs.append((name[7:], payload[6:]))
    assert pairs.pop() == ('done', '[DONE]')
    return [(name, json.loads(payload)) for name, payload in pairs]


def check_stream(wire, file_id):
    frames = events(wire)
    assert frames[-1][0] == 'thread.run.completed'
    result = frames[-1][1]
    assert result['status']=='completed' and result['usage']['completion_tokens']>0
    message, = [row for name,row in frames if name=='thread.message.completed']
    text = message['content'][0]['text']
    marker = '[file:'+file_id+']'
    ref, = text['annotations']
    assert ref['type']=='file_citation' and ref['file_citation']['file_id']==file_id
    assert text['value'][ref['start_index']:ref['end_index']]==ref['text']==marker
    deltas = [chunk['text'] for name,row in frames if name=='thread.message.delta'
              for chunk in row['delta']['content'] if chunk['type']=='text']
    assert ''.join(delta.get('value','') for delta in deltas)==text['value']
    assert [a for delta in deltas for a in delta.get('annotations',[])]==[dict(ref,index=0)]
    tool_step, = [row for name,row in frames if name=='thread.run.step.completed'
                  and row['step_details']['type']=='tool_calls']
    call, = tool_step['step_details']['tool_calls']
    assert call['type']=='file_search' and call['id']
    started = [(i,row,tool) for i,(name,row) in enumerate(frames) if name=='thread.run.step.delta'
               for tool in row['delta']['step_details'].get('tool_calls',[]) if tool['type']=='file_search']
    index,delta,tool = started[0]
    assert len(started)==1 and delta['id']==tool_step['id']
    assert tool=={'type':'file_search','id':call['id'],'file_search':{},'index':0}
    assert index<frames.index(('thread.run.step.completed',tool_step))
    return result,message,tool_step,call,ref,len(frames)


def run(port, ca, keys, model, capacity, out):
    tls = ssl.create_default_context(cafile=ca) if ca else None
    captured, receipts = {}, []

    def request(label, method, path, data=None, *, who='alpha', status=200, media='application/json'):
        assert label not in captured and len(receipts)<20
        client = (HTTPSConnection('127.0.0.1', port, context=tls, timeout=170) if tls else
                  HTTPConnection('127.0.0.1', port, timeout=170))
        with closing(client):
            headers={'Authorization':'Bearer '+keys[who], 'OpenAI-Beta':'assistants=v2'}
            if data is not None:
                headers['Content-Type']=media
                if not isinstance(data,bytes): data=json.dumps(data).encode()
            client.request(method,'/v1'+path,data,headers)
            reply=client.getresponse()
            wire=reply.read((4<<20)+1)
            assert len(wire)<=4<<20 and all(key.encode() not in wire for key in keys.values())
            captured[label]=wire.decode()
            receipts.append(dict(name=label,http_status=reply.status,sha256=digest(wire)))
            (out/'http.json.gz').write_bytes(gzip.compress(json.dumps(captured).encode(),mtime=0))
            (out/'requests.json').write_text(json.dumps(receipts,indent=2)+'\n')
            assert reply.status==status,(label,reply.status,wire[:320])
            return captured[label] if label=='stream' else json.loads(wire)

    raw=SOURCE.read_bytes()
    excerpt=re.search(rb'(?ms)^  "publication": \{.*?^  \},',raw).group()
    revision=json.loads(raw)['publication']['publication_revision']
    boundary='q4t'+secrets.token_hex(12)
    upload=(f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nassistants\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="q4t-publication.txt"\r\n'
            'Content-Type: text/plain\r\n\r\n').encode()+excerpt+f'\r\n--{boundary}--\r\n'.encode()
    file=request('file','POST','/files',upload,media='multipart/form-data; boundary='+boundary)['id']
    search={'type':'file_search','file_search':{'max_num_results':1,'ranking_options':{
        'ranker':'default_2024_08_21','score_threshold':0}}}
    instructions=('Search the attached Q4T publication record for publication_revision. '
                  'Give the revision number and copy the exact citation_marker from the matching search result into your answer.')
    assert str(revision) not in instructions and file not in instructions
    assistant=request('assistant','POST','/assistants',dict(model=model,temperature=0,reasoning_effort='none',
                      tools=[search],instructions=instructions))['id']
    thread=request('thread','POST','/threads',{'messages':[dict(role='user',content=instructions,
                   attachments=[dict(file_id=file,tools=[{'type':'file_search'}])])]})
    store,=thread['tool_resources']['file_search']['vector_store_ids']
    root='/threads/'+thread['id']
    for attempt in range(8):
        state=request('index-'+str(attempt),'GET','/vector_stores/'+store+'/files/'+file)
        if state['status']=='completed': break
        assert state['status']=='in_progress',state.get('last_error')
        time.sleep(2)
    else: raise TimeoutError('Attached project record did not index')
    wire=request('stream','POST',root+'/runs',dict(assistant_id=assistant,stream=True,
                 tool_choice={'type':'file_search'},temperature=0,max_completion_tokens=450))
    run_row,message,step,call,ref,count=check_stream(wire,file)
    answer=message['content'][0]['text']['value']
    assert re.search(r'(?<!\d)'+str(revision)+r'(?!\d)',answer.replace(ref['text'],''))
    assert run_row['assistant_id']==assistant and message['thread_id']==run_row['thread_id']==thread['id']
    assert message['run_id']==step['run_id']==run_row['id']
    path=root+'/messages/'+message['id']
    assert request('message','GET',path)==message
    request('foreign','GET',path,who='beta',status=404)
    step_path=root+'/runs/'+run_row['id']+'/steps/'+step['id']+'?include%5B%5D=step_details.tool_calls%5B%2A%5D.file_search.results%5B%2A%5D.content'
    detailed=request('passage','GET',step_path)
    retrieved,=detailed['step_details']['tool_calls'][0]['file_search']['results']
    assert retrieved['file_id']==file and detailed['id']==step['id']
    assert any('"publication_revision": '+str(revision) in c['text'] for c in retrieved['content'])
    return dict(capacity=capacity,model_requests=1,requests=len(receipts),endpoint_receipts=receipts,
                id=run_row['id'],thread=thread['id'],message=message['id'],call_id=call['id'],
                step=step['id'],file=file,store=store,answer=answer,
                citation=ref,revision=revision,events=count,foreign_status=404,stored_matches=True,
                source_sha256=digest(raw),passage_sha256=digest(excerpt))
