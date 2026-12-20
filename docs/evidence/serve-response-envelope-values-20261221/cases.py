"""Single-token faults on saved Responses receipts and SSE snapshots."""
import json
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parent.parent
BODY = BASE/'serve-response-wire-20261220'
EVENTS = BASE/'serve-sse-wire-20261220'


def fixture():
    bodies, events = [runpy.run_path(str(p/'cases.py'))['fixtures'](BASE) for p in (BODY, EVENTS)]
    rows = []
    for original in bodies['rows'] + events['rows']:
        if not original['name'].endswith('/original') or original['action']=='conversation':
            continue
        stream = original['action'] in ('stream','resume')
        raw = original['raw']
        lines = raw.split('\r\n') if stream else [raw]
        indexes = [i for i,line in enumerate(lines) if line.startswith('data: {') and
                   'response' in json.loads(line[6:])] if stream else [0]

        def add(name, valid, key=None, value=None, *, early=False, settings=None):
            content = list(lines)
            for index in (indexes if settings else [indexes[0] if early else indexes[-1]]):
                obj = json.loads(lines[index][6:] if stream else lines[index])
                response = obj['response'] if stream else obj
                assert early or settings or response['status']=='completed'
                if key is None:
                    continue
                usage = response.get('usage') or {}
                parent = next(owner for owner in (response,usage,usage.get('input_tokens_details',{}),
                    usage.get('output_tokens_details',{})) if key in owner)
                token = str(value(parent[key])) if callable(value) else value
                parent[key] = '@number@'
                payload = json.dumps(obj,separators=(',',':'))
                assert payload.count('"@number@"')==1
                content[index] = ('data: ' if stream else '') + payload.replace('"@number@"',token)
            row = {k:original[k] for k in ('action','id','beta')}
            row.update(request=dict(original['request'], **(settings or {})),
                       raw='\r\n'.join(content), structured=False, valid=valid,
                       position=original.get('position'), early=bool(early or (settings and len(indexes)>1)),
                       name=original['name'].split('/')[0]+'/'+name)
            rows.append(row)

        add('original',True)
        add('output-alias',True,'max_output_tokens','3.20e1')
        add('negative-zero',True,'temperature','-0.0')
        add('native-double',True,'temperature','0.69999999999999996',settings=dict(temperature=0.7))
        add('native-even',True,'temperature','2.9802322387695312e-8',settings=dict(temperature=2**-25))
        add('native-wrong-tie',False,'temperature','2.9802322387695313e-8',settings=dict(temperature=2**-25))
        add('fractional-time',True,'created_at',lambda x:f'{x}.25')
        add('nonnative-double',False,'temperature','0.69999999999999999',settings=dict(temperature=0.7))
        add('bad-time',False,'created_at',lambda x:f'{x}.000000001')
        add('end-round',False,'completed_at',lambda x:f'{x}.000000001')
        add('end-type',False,'completed_at',lambda x:json.dumps(str(x)))
        for key in ('store','background'):
            add(key+'-number',False,key,lambda x:int(x))
            add(key+'-string',False,key,lambda x:json.dumps(str(x).lower()))
        for key in ('temperature','top_p','max_output_tokens','top_logprobs'):
            add(key+'-string',False,key,lambda x:json.dumps(str(x)))
            add(key+'-round',False,key,lambda x:f'{int(x)}.00000000000000000001' if x else '1e-400')
        add('top-p-negative',False,'top_p','-0.25')
        add('top-p-high',False,'top_p','1.1')
        add('count-bool',False,'top_logprobs','false')
        for key in ('input_tokens','output_tokens','total_tokens','reasoning_tokens',
                    'cached_tokens','cache_write_tokens'):
            add(key+'-type',False,key,lambda x:json.dumps(str(x)))
            add(key+'-round',False,key,lambda x:f'{x}.00000000000000000001' if x else '1e-400')
            add(key+'-alias',True,key,lambda x:f'{x}.0')
        add('reasoning-flag',False,'reasoning_tokens','true')
        add('cached-flag',False,'cached_tokens','false')
        add('write-flag',False,'cache_write_tokens','false')
        add('wrong-sum',False,'total_tokens','87')
        if len(indexes)>1:
            add('early-background',False,'background',lambda x:int(x),early=True)
            add('early-output',False,'max_output_tokens','32.000000000000001',early=True)
    return dict(rows=rows,capabilities=events['capabilities'])
