"""Real writer records and aligned terminal/stream controls for partial answers."""
from hashlib import sha256
import copy
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2] if HERE.parent.name == 'evidence' else HERE.parents[1]
PRIOR = ROOT/'docs/evidence/serve-structured-agent-answer-20261215'
GOOD = {'typed','agent-cut','truncated','wait','partial','summary'}
BAD_STATE = {'root-open','agent-open','root-cut','cut-open','partial-open','bad-reasoning','wait-open'}
BAD_STREAM = {'opened-complete','done-incomplete','cut-delta','cut-child','cut-done','cut-agent',
              'partial-delta','partial-label','summary-label'}


def records():
    table = {}
    for path in [PRIOR/'fixed.jsonl',HERE/'summary.jsonl']:
        for row in map(json.loads,path.read_text().splitlines()):
            frames = [json.loads(x[6:]) for x in row['sse'].splitlines() if x.startswith('data: ')]
            assert frames[-1]['response'] == row['response']
            table[row['name']] = dict(request=row['request'],response=row['response'],history=[],events=frames)
    suite = {k:table[k] for k in sorted(GOOD-{'agent-cut'})}
    for name, source, i, status in [
        ('root-open','typed',1,'in_progress'), ('root-cut','typed',1,'incomplete'),
        ('agent-open','typed',0,'in_progress'), ('agent-cut','typed',0,'incomplete'),
        ('wait-open','wait',0,'in_progress'), ('cut-open','truncated',1,'in_progress'),
        ('bad-reasoning','summary',0,'incomplete'), ('partial-open','partial',1,'in_progress')]:
        r = suite[name] = copy.deepcopy(table[source])
        e = r['events']
        end = next(x for x in e if x['type']=='response.output_item.done' and x['output_index']==i)
        for item in (end['item'],r['response']['output'][i],e[-1]['response']['output'][i]):
            assert item['status'] != status
            item['status'] = status
    for name, source, pos, changes in [
        ('opened-complete','typed',8,dict(status='completed')),
        ('done-incomplete','typed',13,dict(status='incomplete')),
        ('cut-delta','truncated',10,dict(delta='wrong')),
        ('cut-child','truncated',4,dict(delta='wrong')),
        ('cut-done','truncated',13,dict(status='completed')),
        ('cut-agent','truncated',7,dict(agent={'agent_name':'other'})),
        ('partial-delta','partial',7,dict(delta='wrong')),
        ('partial-label','partial',12,dict(status='completed')),
        ('summary-label','summary',12,dict(status='incomplete'))]:
        r = suite[name] = copy.deepcopy(table[source])
        event = r['events'][pos]
        if 'agent' in changes:
            for frame in r['events'][2:8]:
                frame.update(changes)
                if 'item' in frame:
                    frame['item'].update(changes)
        elif 'item' in event:
            event['item'].update(changes)
        else:
            event.update(changes)
    assert set(suite) == GOOD|BAD_STATE|BAD_STREAM
    return suite


def clients():
    suite = {}
    for name, r in records().items():
        res, events = r['response'], r['events']
        # Start before the relevant output or interrupt just before the terminal.
        after = 7 if name in ('typed','truncated','root-open','root-cut','opened-complete',
                              'done-incomplete','cut-delta','cut-done','cut-open') else 1
        for suffix,start,end in [('',-1,None),('-resume',after,None),('-recover',-1,-1)]:
            wire = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e,ensure_ascii=False)+
                           '\r\n\r\n' for e in events[start+1:end])
            suite[name+suffix] = dict(id=res['id'], request=r['request'], stream=wire,
                                       after=start,saved=json.dumps(res,ensure_ascii=False))
    return suite


def loopback():
    rows, cases = {}, {}
    for name,r in records().items():
        if name not in ('typed','agent-cut','truncated','partial','root-open','agent-open',
                        'cut-delta','partial-label'):
            continue
        body = r['response']
        body['id'] = 'resp_'+sha256(name.encode()).hexdigest()[:32]
        for event in r['events']:
            if 'response' in event:
                event['response']['id'] = body['id']
        rows[name] = r
        cases[name] = dict(id=body['id'],original=name in GOOD,kinds=[i['type'] for i in body['output']],
                           status=body['status'],count=len(r['events']))
    return rows,cases


if __name__ == '__main__':
    import subprocess
    rows,cases = loopback()
    folder=HERE/'isolated'
    folder.mkdir(mode=0o700)
    payload=''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in rows.values())
    result=subprocess.check_output([sys.argv[1],folder/'objects'],input=payload.encode(),timeout=20)
    assert result.decode().splitlines()==[case['id'] for case in cases.values()]
    (folder/'cases.json').write_text(json.dumps(cases,indent=2)+'\n')


def probabilities():
    original=json.loads((HERE/'probability.json').read_bytes())
    suite={}
    for key in ('complete','cut','delta','done','bytes','candidate'):
        record=copy.deepcopy(original)
        frames=record['events']
        response=frames[-1]['response']
        assert response==record['response']
        if key!='complete':
            frames[-1]['type']='response.incomplete'
            response.update(status='incomplete',completed_at=None,
                            incomplete_details={'reason':'max_output_tokens'})
            response['output'][0]['status']=frames[8]['item']['status']='incomplete'
        if key in ('delta','done'):
            frames[4 if key=='delta' else 6]['logprobs'][0]['logprob']=-5
        elif key=='candidate':
            frames[4]['logprobs'][0]['top_logprobs'][0]['logprob']=-7
        elif key=='bytes':
            response['output'][0]['content'][0]['logprobs'][0]['bytes']=[55]
        request=dict(stream=True,model=response['model'],input='record',top_logprobs=2,
                     include=['message.output_text.logprobs'])
        for label,start,end in [('',-1,None),('-resume',3,None),('-recover',-1,-1)]:
            wire=''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e,ensure_ascii=False)+
                         '\r\n\r\n' for e in frames[start+1:end])
            suite[key+label]=dict(id=response['id'],request=request,stream=wire,
                                  after=start,saved=json.dumps(response,ensure_ascii=False))
    return suite
