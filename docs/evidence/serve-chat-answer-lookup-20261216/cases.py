"""Build positive and negative reads from the previous real Thor transaction."""
from pathlib import Path
import json,gzip


def cases():
    origin=Path(__file__).resolve().parent.parent/'serve-chat-save-memory-20261216/observation.json.gz'
    record=json.loads(gzip.decompress(origin.read_bytes()))['after']['business']
    queries={r['name']:r for r in record['requests']}
    rows=[]
    for label in ('json','sse'):
        source=json.loads(queries[label+'-recovered']['body'])
        key=source['request_id']
        answer=record['wire'][label+'-detail']
        assert source['store'] and source['stream']==(label=='sse')
        assert json.loads(answer)['id']==key
        def add(case,raw,status=200,patch=None):
            row=dict(label=label+'-'+case,id=key,contract={**source,**(patch or {})},raw=raw,status=status)
            rows.append(row)
        add('exact',answer)
        add('absent',record['wire'][label+'-absent'],404)
        add('different-client',record['wire']['foreign'],404)
        add('partial',answer,206)
        add('wrong-count',answer,patch=dict(n=2))
        add('tool-required',answer,patch=dict(tool_choice='required',tools=[
            {'type':'function','function':{'name':'lookup'}}]))
        add('structured',answer,patch={'response_format':{'type':'json_object'}})
        add('truncated',answer[:-1])
        for name in ('id','model','usage','choice','object','finish'):
            data=json.loads(answer)
            if name in ('id','model','object'):
                data[name]='wrong'
            elif name=='usage':
                data['usage']['total_tokens']+=1
            elif name=='choice':
                data['choices'][0]['index']=1
            else:
                data['choices'][0]['finish_reason']=None
            add('wrong-'+name,json.dumps(data))
    return rows
