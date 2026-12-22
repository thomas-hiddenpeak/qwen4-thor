"""Check an ordinary or beta lookup with the same saved ID and known input."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent/'serve-raw-probabilities-20261222'


def cases():
    rows = dict(runpy.run_path(str(SOURCE/'cases.py'))['cases']())
    for beta in ('ordinary','beta'):
        sample = rows['baseline/'+beta+'/stream']
        source = [json.loads(x[6:]) for x in sample['wire'].splitlines() if x.startswith('data: ')]
        for origin in ('implicit','explicit','background'):
            background = origin == 'background'
            body = dict(sample['body'])
            if origin == 'implicit':
                body.pop('store')
            if background:
                body['background'] = True
            for rule, patch in [('same',{}), ('flags',{'background':not background}), ('store',{'store':False}),
                                ('tags',{'metadata':{'job':'other'}}), ('temperature',{'temperature':0.5}),
                                ('choice',{'tool_choice':'required'}), ('parallel',{'parallel_tool_calls':False}),
                                ('limit',{'max_tool_calls':1}), ('missing',{'tool_choice':None}),
                                ('tools',{'tools':[dict(type='function',name='unexpected')]})]:
                for mode in ('get','lookup','live','prefix','resume'):
                    data = deepcopy(source)
                    for entry in data:
                        if 'response' in entry:
                            entry['response']['background'] = background
                    target = data[1 if mode == 'prefix' else -1]['response']
                    if rule == 'missing':
                        del target['tool_choice']
                    else:
                        target.update(patch)
                    flow = dict(get=[],lookup=data[:4],live=data,prefix=data[:4],resume=data[9:])[mode]
                    wire = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in flow)
                    name = '/'.join((origin,rule,beta,mode))
                    yield name, dict(sample,body=body,saved=json.dumps(data[-1]['response']),wire=wire,
                                     after=8 if mode=='resume' else None, mode=mode,valid=rule=='same')
