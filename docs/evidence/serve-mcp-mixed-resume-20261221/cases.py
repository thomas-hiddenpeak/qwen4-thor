"""Rebuild approval follow-ups from archived project reads. Only the mixed rows and SSE are synthetic."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent/'serve-mcp-review-submission-20261221'
STREAM = runpy.run_path(str(HERE.parent/'serve-mcp-approval-correlation-20261216/scenarios.py'))['stream']


def mix(row,conv=False):
    prior,request,body = row['prior'],row['original'],row['body']
    custom = dict(type='custom',name='notes')
    fn = dict(type='function',name='release',strict=True,parameters=dict(
        type='object',additionalProperties=False,properties={},required=[]),output_schema=dict(type='integer'))
    for record in (prior,request):
        record.update(tool_choice='auto',parallel_tool_calls=True,max_tool_calls=3)
        record['tools'].extend([fn,custom])
    prior['output'].extend([
        dict(type='function_call', id='fc',call_id='first',name='release',arguments='{}',status='completed'),
        dict(type='custom_tool_call',id='cc',call_id='last',name='notes',input='record',status='completed')])
    row['results'] = dict(first='794',last='note')
    body['input'] = [dict(type='custom_tool_call_output',call_id='last',output='note'),
                     dict(**body['input'][0],request_id=body['input'][0]['approval_request_id'],reason='reviewed'),
                     dict(type='function_call_output',call_id='first',output='794')]
    row['review'][0]['reason']='reviewed'
    if conv:
        row['history'] = dict(inherited=dict(conversation='conv_first',items=[]))
        request['conversation']='conv_first'
        prior['conversation']=dict(id='conv_first')
        row['reply']['conversation']=dict(id='conv_first')
        body['conversation']=dict(id='conv_first')
        body.pop('previous_response_id')
        row['reply']['previous_response_id']=None
    return row


def frames(resource):
    events = STREAM(resource)
    events[0]['response'] = dict(resource,status='in_progress',output=[],completed_at=None,usage=None)
    return ['event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in events]


def cases():
    source = runpy.run_path(str(PRIOR/'cases.py'))['cases']()
    rows = {}
    for outcome in ('approved','denied'):
        for form in ('only','mixed','conversation'):
            row = deepcopy(source['rows'][outcome])
            if form!='only':
                mix(row,form=='conversation')
            parent = dict(request=row.pop('original'),resource=row.pop('prior'),history=row.pop('history',None),
                          review=row.pop('review'),results=row.pop('results',{}))
            row['source'] = parent
            label = outcome+'/'+form+'/'
            full = frames(row['reply'])
            for mode in ('key','stream','get','resume'):
                clean = deepcopy(dict(row,mode=mode))
                if mode!='key':
                    clean['body']['stream'] = True
                if mode=='stream':
                    clean['reply'] = ''.join(full)
                if mode in ('get','resume'):
                    n = 1 if mode=='get' else 6
                    clean['first'] = ''.join(full[:n])
                    # The service emitted n frames. Tool events from index 1
                    # remain provisional until terminal verification.
                    clean['position'] = 0
                    if mode=='resume':
                        clean['reply'] = ''.join(full[1:])
                prefix = label+mode
                rows[prefix] = clean
                if mode=='resume':
                    rows[prefix+'/skipped'] = dict(clean,reply=''.join(full[6:]),expected='protocol')
                for fault in ('wrong-args','other-parent'):
                    altered = deepcopy(row['reply'])
                    if fault=='wrong-args':
                        altered['output'][0]['arguments'] += ' '
                    elif form=='conversation':
                        altered['conversation'] = dict(id='conv_other')
                    else:
                        altered['previous_response_id'] = 'resp_other'
                    if mode in ('stream','resume'):
                        altered = ''.join(frames(altered)[1 if mode=='resume' else 0:])
                    rows[prefix+'/'+fault] = dict(clean,reply=altered,expected='protocol')
                if mode in ('key','resume'):
                    for status,code in [(401,'invalid_api_key'),(409,'stored_write_outcome_unknown')]:
                        error = dict(error=dict(type='invalid_request_error',param=None,code=code,message='reconcile'))
                        rows[prefix+'/'+code] = dict(clean,status=status,reply=error,expected=code)
                if mode=='stream':
                    continue
                # The saved body or independent decision record is damaged after POST.
                for change in ('flip','reason','owner','target','unknown','duplicate','missing','args','alias','review'):
                    body = deepcopy(clean['body'])
                    approval, = [r for r in body['input'] if r['type']=='mcp_approval_response']
                    if change=='flip':
                        approval['approve'] = not approval['approve']
                    elif change=='reason':
                        approval['reason']='changed'
                    elif change=='owner':
                        if form=='conversation':
                            body['conversation']='conv_changed'
                        else:
                            body['previous_response_id']='resp_other'
                    elif change=='target':
                        body['tools'][0]['server_url']='https://other.invalid/mcp'
                    elif change=='unknown':
                        approval['approval_request_id']='other'
                    elif change=='duplicate':
                        body['input'].append(approval.copy())
                    elif change=='missing':
                        body['input'].remove(approval)
                    elif change=='alias':
                        approval['request_id']='other'
                    elif change in ('args','review'):
                        revised = deepcopy(parent['review'])
                        if change=='args':
                            revised[0]['proposal']['arguments'] += ' '
                        else:
                            revised[0]['approve'] = not revised[0]['approve']
                        rows[prefix+'/'+change] = dict(clean,altered=revised,expected='local')
                        continue
                    rows[prefix+'/'+change] = dict(clean,changed=body,expected='local')
                if form!='only':
                    for i in (0,2):
                        body = deepcopy(clean['body'])
                        body['input'][i]['output'] += 'x'
                        rows[prefix+'/result-'+str(i)] = dict(clean,changed=body,expected='local')
                if mode=='resume':
                    for change in (['scope','request','proposal']+(['order'] if form!='only' else [])):
                        rows[prefix+'/cursor-'+change] = dict(clean,cursor_change=change,expected='cursor')
    return dict(rows=rows,capabilities=source['capabilities'])
