"""Distinguish the submitted approval, the actual tool receipt and an additional echoed decision."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p/'tools/serve_responses').is_dir())
SOURCE = ROOT/'docs/evidence/serve-mcp-mixed-resume-20261221'
MIXED = runpy.run_path(str(SOURCE/'cases.py'))


def append_echo(row, edit):
    if edit == 'native':
        return
    sent, = (x for x in row['body']['input'] if x['type']=='mcp_approval_response')
    echo = dict(sent, id='decision', request_id=sent['approval_request_id'])
    if edit == 'flip':
        echo['approve'] = not echo['approve']
    elif edit == 'target':
        echo.update(approval_request_id='other',request_id='other')
    elif edit == 'missing':
        echo.pop('reason')
    elif edit == 'reason':
        echo['reason']='changed'
    elif edit == 'null':
        echo['reason']=None
    elif edit == 'empty':
        echo['reason']=''
    else:
        assert edit=='match'
    payload = row['reply']
    if isinstance(payload, str):
        start, last = payload.rsplit('data: ',1)
        terminal = json.loads(last)
        assert terminal['type']=='response.completed'
        terminal['response']['output'].append(echo)
        row['reply']=start+'data: '+json.dumps(terminal)+'\r\n\r\n'
    else:
        payload['output'].append(echo)


def cases():
    base = MIXED['cases']()
    rows = {}
    for label,row in base['rows'].items():
        if label.count('/')!=2:
            continue
        assert row['expected'] in ('approved','denied')
        changes = ['native','match','flip','target','reason','null','empty']
        if '/only/' not in label:
            changes.append('missing')
        for edit in changes:
            sample = deepcopy(row)
            append_echo(sample,edit)
            sample['target'] = row['expected'] if edit in ('native','match') else 'protocol'
            rows[label+'/'+edit]=sample
    return dict(rows=rows,capabilities=base['capabilities'])
