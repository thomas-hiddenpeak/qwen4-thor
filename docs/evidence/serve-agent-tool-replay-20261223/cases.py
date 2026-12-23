"""Reuse the Thor route transcript. Mutate single public identity fields."""
from copy import deepcopy
import gzip
import json
from pathlib import Path


def cases(root):
    here = Path(root)/'docs/evidence/serve-agent-custom-route-20261223'
    rows = {v['name']: v for name in ('first', 'restart')
            for v in json.loads(gzip.decompress((here/(name+'.json.gz')).read_bytes()))['requests']}
    direct = rows['direct']
    request, stream = direct['request'], direct['body']
    call, = stream[-1]['response']['output']
    item, = rows['follow']['request']['input']
    assert item['call_id'] == call['call_id'] and stream[2:] == rows['safe-resume']['body']
    assert rows['restored']['body'] == rows['stored']['body']
    samples = {}

    def add(key, index=None, changes=None, *, nested=False, closed=False, good=False, offset=4):
        if closed:
            payload = deepcopy(rows['restored']['body'])
            owner = payload['output'][0]
        else:
            payload = deepcopy(stream)
            owner = payload[index] if index is not None else None
            if index == -1:
                owner = owner['response']['output'][0]
            elif nested:
                owner = owner['item']
        if changes:
            owner.update(changes)
        assert key not in samples
        samples[key] = dict(request=request, payload=payload, offset=None if closed else offset,
                            result=item, answer=good)

    add('stored', closed=True, good=True)
    for n in range(1, len(stream)):
        add('cut-'+str(n), good=True, offset=n)
    agent = dict(agent_name='root/helper')
    for pos, index, inside, saved in [('stored', None, False, True), ('start', 2, True, False),
                                      ('close', -2, True, False), ('terminal', -1, False, False)]:
        for key, change in [('agent', dict(agent=agent)), ('action', dict(action='list_agents')),
                            ('agent-null', dict(agent=None)), ('role', dict(role='assistant')),
                            ('conflict', dict(call_id=None if saved else 'other')), ('extension', dict(client_tag='example'))]:
            add(pos+'-'+key, index, change, nested=inside, closed=saved, good=key=='extension')
    right = {k:call[k] for k in ('name', 'call_id', 'caller')}
    right.update(namespace=None, item_id=call['id'])
    for pos, index in [('added', 2), ('delta', 3), ('done', -3), ('completed', -2)]:
        add(pos+'-matching', index, right, good=True)
        for key, value in [('agent', agent), ('agent-null', None), ('action', 'list_agents'),
                           ('call_id', 'call_other'), ('caller', dict(type='program', caller_id='p')),
                           ('caller-extra', dict(type='direct', caller_id='p')),
                           ('name', 'other'), ('item_id', 'other'), ('namespace', 'project'),
                           ('call-null', None), ('role', 'assistant')]:
            field = {'agent-null':'agent', 'caller-extra':'caller', 'call-null':'call_id'}.get(key, key)
            add(pos+'-'+key, index, {field:value})
    return samples
