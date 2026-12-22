"""Same SDK lookup before or after the transport has parsed the response."""
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ORIGIN = HERE.parent/'serve-responses-business-20261109/business-01'
PROB = HERE.parent/'serve-raw-probabilities-20261222'


def tool():
    request = json.loads((ORIGIN/'tool.request.json').read_bytes())['request']
    frames = [json.loads(x[6:]) for x in (ORIGIN/'tool.wire').read_bytes().splitlines()
              if x.startswith(b'data: ')]
    assert request['tool_choice'] == 'required' and len(frames) == 30
    for event in frames:
        if 'response' in event:
            assert 'tool_choice' not in event['response']
            event['response']['tool_choice'] = request['tool_choice']
    saved = frames[-1]['response']
    assert saved['output'][0]['name'] == 'read_project_record'
    wire = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in frames[:4])
    return dict(body=request,id=saved['id'],include=[],wire=wire,saved=json.dumps(saved),valid=True)


def controls(sample):
    yield 'tool', sample
    data = json.loads(sample['saved'])
    for name, patch in [('id',dict(id='resp_other')), ('choice',dict(tool_choice='none')),
                        ('metadata',dict(metadata={'other':'1'})), ('status',dict(status='in_progress'))]:
        yield name,dict(sample, saved=json.dumps(dict(data,**patch)),valid=False)
    yield 'duplicate',dict(sample,saved='{"id":"resp_other",'+sample['saved'][1:],valid=False)
    yield 'partial',dict(sample,status=206,valid=False)
    yield 'media',dict(sample,media='text/plain',valid=False)
    for code in (401,404,429,503):
        yield str(code),dict(sample,status=code,saved='{"error":{"message":"lookup failed"}}',valid=False)


def cases():
    rows = dict(runpy.run_path(str(PROB/'cases.py'))['cases']())
    original = tool()
    for route in ('ordinary','beta'):
        scores = [(k.split('/')[0],v) for k,v in rows.items() if k.endswith('/'+route+'/lookup')]
        for key, row in scores + list(controls(original)):
            for kind in ('typed','raw'):
                yield '/'.join((key,route,kind)),dict(row,beta=route=='beta',raw=kind=='raw')
