"""Replay a pending release lookup with the same local facts as cancellation."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PREV = HERE.parent/'serve-cancel-preflight-20261222'
RULES = ('complete','opaque','no-history','reference','wrong-history','dispatch-id','dispatch-duplicate',
         'replaced-result','missing-reference','schema-reference','moderation-mode','prior-id','original-id',
         'mcp-same','mcp-name','mcp-denied','mcp-cut-args','mcp-partial','receipt-id','completed','wrong-response','self-parent','original-terminal')


def cases():
    source = dict(runpy.run_path(str(PREV/'cases.py'))['cases']())
    for rule in RULES:
        parent = 'target' if rule.startswith('mcp-') else 'conversation' if rule in ('original-id','original-terminal') else 'previous_response_id'
        scenario = 'complete' if rule in ('original-id','prior-id','completed','wrong-response','self-parent','original-terminal') else rule
        for state in (('completed',) if rule in ('completed','wrong-response','self-parent','original-terminal') else ('queued','in_progress')):
            for method in ('key','id'):
                for route in ('ordinary','beta'):
                    row = deepcopy(source['/'.join((parent,scenario,route))])
                    body,snap = row['body'],row['stored']
                    body['stream'] = False
                    body.pop('stream_options',None)
                    if state!='completed':
                        snap.update(status=state,completed_at=None,usage=None,output=[])
                    if rule in ('prior-id','self-parent'):
                        row['history'].pop('program_dispatches')
                        snap['id'] = row['id'] = body['previous_response_id']
                    if rule in ('original-id','original-terminal'):
                        proof = row['history']['program_dispatches'][0]
                        snap['id'] = row['id'] = proof['response_id']
                    if rule in ('receipt-id','wrong-response'):
                        if method=='key':
                            snap['previous_response_id'] = 'resp_another'
                        else:
                            snap['id'] = 'resp_another'
                    yield '/'.join((rule,state,method,route)),dict(
                        body=body,stored=snap,history=row['history'],approvals=row['approvals'],
                        id=row['id'],lookup=method=='key',beta=route=='beta')
