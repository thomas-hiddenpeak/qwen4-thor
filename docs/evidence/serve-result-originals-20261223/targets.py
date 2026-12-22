"""Explicit result item IDs with omitted targets in the original wire data."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / 'serve-prompt-results-20261223'
GOOD = ('absent','null','null-fields','direct','parts','parallel','name','ns','paired',
        'other-reference','sibling','explicit')
BAD = ('missing','extra','changed-id','changed-type','changed-target','changed-text','changed-role',
       'changed-owner','changed-name','changed-namespace','changed-status','two-originals','unexpected',
       'no-target','no-status','no-type','null-output','wrong-type','unmatched','swapped','renamed',
       'different-arguments','crosswire')
PAGES = ('page-owner','page-text','page-id','page-key','page-status')
PROOF = ('margin','retained-only','retained-and-template')


def build(history, mode, stage, rule, *, initial=False):
    later = stage == 'later'
    original = stage == 'ordinary'
    parallel = rule in ('parallel','sibling','swapped','unmatched')
    base = 'parallel' if parallel else rule if rule in ('parts','direct','ns') else 'named'
    s = deepcopy(history[mode+'/'+('later' if later else 'parent')+'/'+base])
    data = [t for page in s['pages'] for t in page['data']]
    before = s['before']['items']
    offset = len(before) if later else 0
    items = s['fv' if later else 'pv']['definition']['request']['input']
    p = 4 if parallel else 3
    call = items[p-1]
    row = items[p]
    public = data[offset+p]
    if parallel:
        call['name'] = data[offset+p-1]['name'] = 'record'
        if not later:
            before[p-1]['name'] = 'record'
    if rule=='name' and not initial:
        # Keep the selector but supply an explicit completed status.
        row['status'] = 'completed'
    if rule=='attribution':
        row['created_by'] = public['created_by'] = 'foreign'
        if not later:
            before[p]['created_by'] = 'foreign'
    if rule=='null-fields':
        del row['name'], public['name']
        if not later:
            del before[p]['name']
        row.update(name=None,namespace=None,status=None)
    row['id'] = public['id']
    row.pop('call_id',None)
    if rule in ('null','null-fields','ns'):
        row['call_id'] = None
    if rule=='explicit':
        row['call_id'] = public['call_id']
    originals = [] if rule=='explicit' else [deepcopy(public)]
    if rule in ('paired','other-reference'):
        extra = p-1 if rule=='paired' else 1
        items[extra] = dict(id=data[offset+extra]['id'])
        originals.append(deepcopy(data[offset+extra]))
    if rule=='sibling':
        items[p+1].pop('call_id')
        items[p+1]['name'] = 'record'
        public2 = data[offset+p+1]
        public2['name'] = 'record'
        if not later:
            before[p+1]['name'] = 'record'
    if rule=='missing':
        originals.clear()
    if rule=='extra':
        originals.append(dict(public,id='extra'))
    if rule=='changed-id':
        originals[0].update(id='other')
    if rule=='changed-type':
        originals[0].update(type='custom_tool_call_output')
    if rule=='changed-target':
        originals[0].update(call_id='other')
    if rule=='changed-text':
        originals[0].update(output='edited')
    if rule=='changed-role':
        originals[0].update(role='user')
    if rule=='changed-owner':
        originals[0].update(caller=dict(type='program',caller_id='other'))
    if rule=='changed-name':
        originals[0].update(name='other')
    if rule=='changed-namespace':
        originals[0].update(namespace='other')
    if rule=='changed-status':
        originals[0].update(status='incomplete')
    if rule=='two-originals':
        originals.append(deepcopy(public))
    if rule=='unexpected':
        row['other'] = None
    if rule=='no-target':
        originals[0].pop('call_id')
    if rule=='no-status':
        originals[0].pop('status')
    if rule=='no-type':
        originals[0].pop('type')
    if rule=='null-output':
        row['output'] = None
    if rule=='wrong-type':
        row['type'] = 'custom_tool_call_output'
    if rule=='unmatched':
        # Without the original this is ambiguous at that slot.
        originals.clear()
    if rule=='swapped':
        originals[0]['call_id'] = 'cold'
    if rule=='renamed':
        row['name'] = 'other'
    if rule=='different-arguments':
        row['output'] = 'other'
    if rule=='crosswire':
        row['id'] = s['next']['id']
    if rule=='page-id':
        public['id'] = 'different'
    if rule=='page-key':
        public['call_id'] = 'other'
    if rule=='page-owner':
        public['caller'] = dict(type='direct')
    if rule=='page-text':
        public['output'] = 'replaced'
    if rule=='page-status':
        public['status'] = 'incomplete'
    if original:
        s['source']['request']['input'][:0] = items[2:]
        del items[2:]
    if later:
        s['promptItems'] = originals
    else:
        s['source']['history']['referenced_items'] = originals
    if rule in PROOF:
        result = s['body']['input'][-1]
        result['id'] = data[-1]['id']
        result['call_id'] = None
        s['proof']['stored_items'] = [deepcopy(data[-1])]
        if rule=='retained-only':
            s['proof']['stored_items'][0]['call_id'] = 'another'
        if rule=='margin':
            s['proof']['stored_items'][0]['output'] = 'different'
    s['pages'] = []
    limit = s['limit']
    for i in range(0,len(data),limit):
        page = data[i:i+limit]
        s['pages'].append(dict(object='list',data=page,first_id=page[0]['id'],last_id=page[-1]['id'],
                               has_more=i+limit<len(data)))
    s['calls'] = 1+len(s['pages'])
    s['outcome'] = 'ok' if rule in GOOD+('retained-and-template',) else 'invalid'
    return s


def cases(*, initial=False):
    history = runpy.run_path(str(PREVIOUS/'history.py'))['cases']()
    return {mode+'/'+stage+'/'+rule:build(history,mode,stage,rule,initial=initial)
            for mode in ('get','key','ok') for stage in ('ordinary','parent','later')
            for rule in GOOD+BAD+PAGES+PROOF+(() if initial else ('attribution',))
            if (mode!='ok' or rule in GOOD+PAGES+('retained-and-template',)) and (stage=='later' or rule not in PROOF)}
