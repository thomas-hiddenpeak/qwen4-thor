"""Replay the real missing-timetable refusal and a subsequent stored Run on the sealed service."""
import gzip
import json
from http.client import HTTPConnection
from pathlib import Path
import re
import tarfile


def terminal(row, kind):
    events = [json.loads(line[6:]) for line in row['body'].splitlines() if line.startswith('data: {')]
    completed, = [value for value in events if value.get('object')==kind and value.get('status')=='completed']
    assert row['body'].strip().endswith('data: [DONE]')
    return completed


def check(wire):
    assert set(wire)=={'assistant','first','new_message','second','history','stored_first','stored_second'}
    assert all(row['status']==200 for row in wire.values())
    first, second = [terminal(wire[name], 'thread.message') for name in ('first','second')]
    previous, = first['content']
    assert previous['type']=='refusal' and previous['refusal'].strip()
    part, = second['content']
    assert part['type']=='text'
    answer=part['text']['value'].strip()
    assert all(re.search(r'\b'+token+r'\b',answer,re.I) for token in ('774','STOPPED','13'))
    assert 'file' in answer.lower() and len(re.findall(r'[.!?](?=\s|$)',answer))==1
    for name, message in [('first',first),('second',second)]:
        run=terminal(wire[name],'thread.run')
        assert run==json.loads(wire['stored_'+name]['body'])
        assert run['thread_id']==first['thread_id']==message['thread_id'] and run['id']==message['run_id']
        assert wire[name]['request']['assistant_id']==run['assistant_id']
    history=json.loads(wire['history']['body'])['data']
    assert [m['role'] for m in history]==['user','assistant','user','assistant']
    assert history[1]==first and history[3]==second and first['id']!=second['id']
    return dict(refusal=previous['refusal'], answer=answer, thread=first['thread_id'],
                runs=[m['run_id'] for m in (first,second)], requests=len(wire), generations=2)


def exercise(port, key, out, after_first):
    with tarfile.open(Path(__file__).resolve().parents[2]/'serve-handover-writing-20261213/runs.tar.gz') as archive:
        original=json.loads(gzip.decompress(archive.extractfile('followup/http.json.gz').read()))
    wire={}
    def send(tag,path,body=None):
        connection=HTTPConnection('127.0.0.1',port,timeout=75)
        try:
            headers={'Authorization':'Bearer '+key,'Content-Type':'application/json','OpenAI-Beta':'assistants=v2'}
            connection.request('GET' if body is None else 'POST','/v1'+path,
                               None if body is None else json.dumps(body),headers)
            response=connection.getresponse(); data=response.read(2**21+1)
            assert len(data)<=2**21
            wire[tag]=dict(status=response.status,path=path,request=body,body=data.decode())
            assert response.status==200,(tag,response.status)
            return wire[tag]
        finally:connection.close()
    try:
        bot=json.loads(send('assistant','/assistants',original['assistant']['request'])['body'])['id']
        # The explicit private profile and its client policy both permit 256 output tokens.
        first=send('first','/threads/runs',dict(original['first']['request'],assistant_id=bot,max_completion_tokens=256))
        row=terminal(first,'thread.run');thread='/threads/'+row['thread_id']
        message=terminal(first,'thread.message')
        assert message['content'][0]['type']=='refusal'
        after_first()
        send('new_message',thread+'/messages',original['new_message']['request'])
        second=send('second',thread+'/runs',dict(original['second']['request'],assistant_id=bot,max_completion_tokens=256))
        latest=terminal(second,'thread.run')
        send('history',thread+'/messages?order=asc&limit=20')
        for tag,value in [('stored_first',row),('stored_second',latest)]:
            send(tag,thread+'/runs/'+value['id'])
        return check(wire)
    finally:
        (out/'typed-history.http.json.gz').write_bytes(gzip.compress(json.dumps(wire).encode(),mtime=0))
