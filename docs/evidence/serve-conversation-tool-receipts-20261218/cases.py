"""Transport fixtures from native conversation writes, plus single-fault controls."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent/'serve-sdk-reference-receipts-20261218'


def load(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def fixtures():
    corpus = load(PRIOR/'results.json.gz')['fixtures']
    rows = corpus['rows']
    records = {row['label']: row for row in load(HERE/'native.json.gz')}
    real = {}
    for label, original in records.items():
        if not label.endswith('/original') or original['status'] != 200:
            continue
        name = label.split('/')[0]
        replay = records[name+'/replay']
        assert replay['status'] == 200 and replay['reply'] == original['reply']
        assert replay['body'] == dict(original['body'], q4t_replay_only=True)
        assert all(replay[k] == original[k] for k in ('scope', 'method', 'target', 'key'))
        example = dict(name='native/'+name, expected=True, reply=replay['reply'],
                       **{k:original[k] for k in ('body','target','key')})
        real[name] = example
        rows.append(example)

    def reject(label, index, changes, *, source='paired-refs', replace=None):
        case = deepcopy(real[source])
        case.update(expected=False, name='invalid/'+label)
        items = case['reply']['data']
        if replace is not None:
            items[index] = dict(items[replace], id=items[index]['id'])
        items[index].update(changes)
        rows.append(case)

    for index, changes in enumerate((
        dict(call_id=[], arguments={}, name=None, namespace=1, status='failed',
             created_by=None, async_=1, async_alias=False, input='x'),
        dict(call_id=None, name='other', namespace='other', created_by=3, output=False,
             caller=dict(type='program',caller_id='owner'), async_=True),
        dict(call_id=True, input={}, name=None, namespace=[], async_=None, status='completed',
             arguments='{}', created_by='agent'),
        dict(call_id=42, name='read', namespace='other', status='completed', output=[1]),
    )):
        for key, value in changes.items():
            field = {'async_':'async','async_alias':'async_'}.get(key,key)
            reject(f'field-{index}-{field}',index,{field:value})
    for i, caller in enumerate((False, {}, dict(type='direct', caller_id='p'),
                                dict(type='program'), dict(type='program',caller_id=7),
                                dict(type='other'), dict(type='program',caller_id='p',extra=True))):
        reject(f'caller-{i}',i%4,dict(caller=caller))
    for i, fields in enumerate((dict(name=2, arguments=[], server_label=False, approve=False),
                                dict(approve=0, request_id='other', approval_request_id=None,
                                     reason={}, server_label='private'))):
        for field, value in fields.items():
            reject(f'approval-{i}-{field}', i, {field:value}, source='approval-refs')
    reject('custom-kind',1,dict(call_id='two'))
    reject('function-kind',3,dict(call_id='one'))
    reject('reverse-kind',0,dict(call_id='two'),source='reverse-refs')
    reject('reverse-owner',2,dict(caller=dict(type='program',caller_id='')),source='reverse-refs')
    reject('duplicate-result',3,{},replace=1)
    reject('ambiguous-call',2,{},replace=0)
    reject('nested-extra',1,dict(output=[dict(type='input_text',text='a',file_id='x')]),source='custom-refs')
    reject('missing-resolved-id',1,{},source='direct-refs')
    del rows[-1]['reply']['data'][1]['call_id']
    assert len(real) == 46 and len({c['name'] for c in rows}) == len(rows)
    return corpus
