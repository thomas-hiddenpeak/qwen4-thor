"""Exercise client routing with real reply bytes and separate synthetic fault controls."""
from hashlib import sha256
from pathlib import Path
import json
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def fixtures():
    original = runpy.run_path(str(HERE.parent/'serve-response-control-targets-20261218/cases.py'))['fixtures']()
    cases = {r['name']:r for r in original['rows']}
    stage = HERE.parent/'serve-responses-sdk-business-20261128'
    raw = (stage/'requests.json').read_bytes()
    assert sha256(raw).hexdigest()==json.loads((stage/'business.json').read_bytes())['request_evidence_sha256']
    beta = next(c['reader'] for c in json.loads(raw) if c['reader']['beta'])
    first, second = beta['pages']
    assert first['more'] and not second['more'] and 'after='+first['id'] in beta['requests'][3]['query']
    rid = beta['requests'][2]['path'].split('/')[3]
    rows = []

    def add(name, action, code=200, *, selector=True, multi=False):
        item = cases.get(action, cases['recover'])
        body, key, reply = item['body'], item['response_id'], item['raw']
        if action in ('items','next'):
            key = rid
            page = first if action=='items' else second
            value = dict(id=page['id'], type='message', role=page['role'],
                         content=[dict(type='input_text',text=t) for t in page['text']])
            reply = json.dumps(dict(object='list', data=[value], first_id=value['id'],
                               last_id=value['id'], has_more=page['more']))
        if action in ('compact','count'):
            body = dict(model=body['model'], input=[dict(role='user',content='42')])
        if code!=200:
            reply = json.dumps(dict(error=dict(message='fixture', code={
                409:'stored_write_outcome_unknown',404:'object_not_found'}.get(code,'probe'))))
        rows.append(dict(name=name, action=action, beta=selector, multi=multi, status=code,
                         id=key, body=body, raw=reply, after=first['id'] if action=='next' else None))

    for action in ('recover','stream','retrieve','project','cancel'):
        add(action,action)
        add(action+'-multi',action,multi=True)
        add(action+'-regular',action,selector=False)
        add(action+'-redirect',action,307)
    add('unconfirmed','recover',409)
    add('not-found','retrieve',404)
    add('rate','recover',429)
    add('cancel-lost','cancel','lost')
    add('items','items')
    add('next','next')
    for action in ('create','direct-cancel','compact','count','delete'):
        # Never send a second mutation, even after loss or explicit retry advice.
        add(action,action,'lost' if action in ('create','delete') else 503)
    # Resume-only API added in this revision. Reuse a contiguous suffix of
    # the recorded stream, with isolated negative controls for cursor safety.
    frames = cases['stream']['raw'].split('\r\n\r\n')
    assert not frames.pop() and len(frames)==10
    for i, frame in enumerate(frames):
        assert json.loads(frame.split('data: ')[1])['sequence_number']==i
    for name, position, status in [
            ('resume',None,200), ('resume-zero',0,200), ('resume-project',1,200),
            ('resume-regular',1,200), ('resume-multi',1,200),
            ('resume-redirect',1,307), ('resume-lost',1,'lost'), ('resume-not-found',1,404),
            ('resume-gap',1,200), ('resume-truncated',1,200), ('resume-foreign',1,200)]:
        add(name,'stream',status,selector=name!='resume-regular',multi=name=='resume-multi')
        item = rows[-1]
        item.update(action='resume', position=position)
        if status!=200:
            continue
        suffix = frames[0 if position is None else position+1:]
        if name=='resume-gap':
            suffix.pop(0)
        if name=='resume-truncated':
            suffix.pop()
        if name=='resume-foreign':
            event, data = suffix[-1].split('data: ')
            terminal = json.loads(data)
            terminal['response']['metadata'] = {'tenant':'other'}
            suffix[-1] = event+'data: '+json.dumps(terminal)
        item['raw'] = ''.join(frame+'\r\n\r\n' for frame in suffix)
    return dict(rows=rows,capabilities=original['capabilities'])
