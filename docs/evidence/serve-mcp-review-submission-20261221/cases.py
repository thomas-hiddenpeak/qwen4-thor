"""Use recorded project approvals as data only. Never contact the original server."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

EVIDENCE = Path(__file__).resolve().parents[1]


def cases():
    source = runpy.run_path(str(EVIDENCE/'serve-mcp-approval-correlation-20261216/scenarios.py'))
    samples = source['rows']()
    caps = runpy.run_path(str(EVIDENCE/'serve-sse-wire-20261220/cases.py'))['fixtures'](EVIDENCE)['capabilities']
    rows = {}
    for result in ('approved', 'denied'):
        case = samples[result+'/json/ok']
        prior, saved = [json.loads(case[name]) for name in ('prior','saved')]
        original, body = case['initial'], case['request']
        for value in (prior, saved, original, body):
            server, = value['tools']
            assert not set(server).intersection(('authorization','headers','tunnel_id'))
            server['server_url'] = 'https://q4t.invalid/mcp'
        proposal = prior['output'][-1]
        decision, = body['input']
        assert proposal['name']=='read_project_record'
        assert decision==dict(type='mcp_approval_response', approval_request_id=proposal['id'],
                              approve=(result=='approved'))
        assert saved['previous_response_id']==body['previous_response_id']==prior['id']
        review = dict(proposal=proposal, approve=decision['approve'])
        sample = dict(original=original,prior=prior,review=[review],body=body,rid=saved['id'],
                      expected=result,reply=saved)
        rows[result] = sample
        # A previous response can hide a different pending operation. A receipt
        # in this output must never reopen the same ID, even in reverse order.
        for tail in (True, False):
            for same in (True, False):
                receipt = saved['output'][0]
                if not same:
                    receipt = dict(receipt,approval_request_id='mcpr_other')
                output = [*prior['output'],receipt] if tail else [receipt,*prior['output']]
                settings = dict(previous_response_id='resp_earlier',max_tool_calls=2)
                rows[f'{result}/prior-{tail}-{same}'] = dict(
                    inspect=True,original=dict(original,**settings),prior=dict(prior,output=output,**settings),
                    expected='consumed' if same else 'distinct')
        for key in ('id','type','name','server_label','arguments'):
            altered = dict(proposal)
            altered[key] += ' ' if key=='arguments' else '_other'
            rows[result+'/changed-'+key] = dict(sample,review=[dict(review,proposal=altered)],expected='local')
        for label,items in [('empty',[]), ('twice',[review,review]), ('missing',[dict(proposal=proposal)]),
                            ('coerced',[dict(review,approve=int(review['approve']))])]:
            rows[result+'/'+label] = dict(sample,review=items,expected='local')
        for code, status in [('stored_write_outcome_unknown',409),('idempotency_key_conflict',409),
                             ('invalid_api_key',401)]:
            error = dict(error=dict(type='invalid_request_error',param=None,code=code,message='reconcile'))
            rows[result+'/'+code] = dict(sample,reply=error,status=status,expected=code)
        for label in ('arguments','approval_request_id','opposite','other-parent','missing','repeat'):
            bad = deepcopy(saved)
            call = bad['output'][0]
            if label=='opposite':
                other = 'denied' if result=='approved' else 'approved'
                peer = json.loads(samples[other+'/json/ok']['saved'])['output'][0]
                call.update({k:peer[k] for k in ('status','error','output')})
            elif label=='other-parent':
                bad['previous_response_id'] = 'resp_other'
            elif label=='missing':
                bad['output'].pop(0)
            elif label=='repeat':
                bad['output'].insert(1,dict(call,id='mcp_other'))
            else:
                call[label] += ' ' if label=='arguments' else '_other'
            rows[result+'/receipt-'+label] = dict(sample,reply=bad,expected='protocol')
        # Synthetic SSE around the same captured receipt, including the original operation.
        for label in ('ok','arguments','opposite'):
            reply = saved if label=='ok' else rows[result+'/receipt-'+label]['reply']
            events = source['stream'](reply)
            events[0]['response'] = dict(reply,status='in_progress',output=[],usage=None,completed_at=None)
            data = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in events)
            rows[result+'/sse-'+label] = dict(sample,reply=data,body=dict(body,stream=True),
                                              expected=result if label=='ok' else 'protocol')
    return dict(rows=rows,capabilities=dict(responses=dict(creation_receipt=caps['responses']['creation_receipt'])))
