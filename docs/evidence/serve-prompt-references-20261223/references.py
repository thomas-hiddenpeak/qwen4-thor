"""Trusted originals are separate from both response pages and new tool outputs."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / 'serve-prompt-results-20261223'

GOOD = ('declaration','missing-type','null-type','message','pair','custom','custom-direct',
        'chosen-result','search','both','reordered-proof','inline','stored-contract','inline-choice','both-targets')
PAGE = ('page-id','page-output','page-call','page-text','page-swap','page-declaration')
BAD = ('absent','unused','extra','duplicate','twice','wrong-id','unknown','no-type','unexpected-key',
       'wrong-role','raw-secret','wrong-target','wrong-kind','wrong-order','partial','missing-status',
       'pending','caller','crossed','unproven','spoof','shadow','arguments','search-id','input-leak',
       'tampered-prefix','before-id','ordinary-conflict','changed-choice','literal-result')
LATER = ('collision','pending-target','split-proof','proof-leak','new-id','new-call','override')
RESUME = ('cursor-text','cursor-id','cursor-order')


def build(history, mode, stage, rule):
    later = stage == 'later'
    old = 'custom-direct' if rule=='custom-direct' else 'custom' if rule in ('custom','missing-status') else 'named'
    s = deepcopy(history[mode+'/'+stage+'/'+old])
    data = [row for page in s['pages'] for row in page['data']]
    before = s['before']['items']
    pos = len(before) if later else 0
    definition = s['fv' if later else 'pv']['definition']['request']
    items = definition['input']
    selected = [1,2,3]
    if rule in ('declaration','missing-type','null-type','inline','ordinary-conflict','override'):
        selected = [1]
    if rule in ('chosen-result','literal-result'):
        selected = [3]
    if rule in ('message','page-text','cursor-text','cursor-id','cursor-order'):
        text = dict(type='message',id='item_literal',role='user',status='completed',
                    content=[dict(type='input_text',text='{{ value }} and {{ topic }}')])
        items.append({})
        data.insert(pos+4,text)
        if not later:
            before.insert(4,deepcopy(text))
        selected = [1,4]
    if rule in ('search','search-id'):
        call = dict(type='tool_search_call',call_id='found',arguments={},execution='client',
                    status='completed',id='original_search')
        found = dict(type='tool_search_output',call_id='found',tools=deepcopy(data[pos+1]['tools']),
                     execution='client',status='completed',id='original_output')
        items[1:2] = [{},{}]
        data[pos+1:pos+2] = [call,found]
        if not later:
            before[1:2] = deepcopy([call,found])
        selected = [1,2]
    if rule in ('stored-contract','literal-result'):
        # A stored pair has its own invocation-time binding. A literal
        # invocation must still obey the currently active schema.
        target = data[pos+2]
        name = 'former' if later else 'version'
        target['name'] = data[pos+3]['name'] = items[2]['name'] = name
        data[pos+3]['output'] = '{"rev":"prior"}'
        if later:
            # Keep the active "version" custom tool for the new call.
            tool = dict(deepcopy(data[1]['tools'][0]),name=name)
            for t in (items[1],data[pos+1]):
                t['tools'].append(deepcopy(tool))
        else:
            before[2:4] = deepcopy(data[2:4])
    proof = []
    for i in selected:
        source = deepcopy(data[pos+i])
        ref = {'id':source['id']}
        if rule != 'missing-type':
            ref.update(type=None if rule=='null-type' else 'item_reference')
        items[i] = ref
        proof.append(source)
    if later:
        s['promptItems'] = proof
    else:
        s['source']['history']['referenced_items'] = proof
    if rule=='both':
        other = s['pv' if later else 'fv']['definition']['request']['input']
        original = deepcopy(data[1 if later else len(before)+1])
        other[1] = dict(id=original['id'])
        if later:
            s['source']['history']['referenced_items'] = [original]
        else:
            s['promptItems'] = [original]
    if rule=='inline' and not later:
        original = before[len(items)]
        s['source']['request']['input'] = [dict(id=original['id'])]
        proof.append(deepcopy(original))
    if rule=='reordered-proof':
        proof.reverse()
    if rule=='absent':
        proof.clear()
    if rule=='unused':
        proof.append(dict(proof[0],id='spare'))
    if rule=='extra':
        items[1]['name'] = 'extra'
    if rule=='duplicate':
        proof.append(deepcopy(proof[0]))
    if rule=='twice':
        items[2] = deepcopy(items[1])
    if rule=='wrong-id':
        items[1]['id'] = 'elsewhere'
    if rule=='unknown':
        proof[0]['type'] = 'unsupported'
    if rule=='no-type':
        proof[0].pop('type')
    if rule=='unexpected-key':
        proof[0]['metadata'] = {}
    if rule=='wrong-role':
        proof[0]['role'] = 'user'
    if rule=='raw-secret':
        proof[0]['tools'] = [dict(type='mcp',server_label='local',authorization='must-not-leak')]
    if rule=='wrong-target':
        proof[2]['call_id'] = 'other'
    if rule=='wrong-kind':
        proof[2]['type'] = 'custom_tool_call_output'
    if rule=='wrong-order':
        items[2:4] = reversed(items[2:4])
    if rule=='partial':
        items.pop()
        proof.pop()
    if rule=='missing-status':
        del proof[1]['status']
    if rule=='pending':
        proof[2]['status'] = 'in_progress'
    if rule=='caller':
        proof[1]['caller'] = dict(type='program',caller_id='past')
    if rule=='crossed':
        proof[2]['name'] = 'other'
    if rule=='unproven':
        original = proof.pop()
        items[3] = {k:v for k,v in original.items() if k not in ('id','status')}
    if rule=='spoof':
        proof[0]['tools'] = []
    if rule=='shadow':
        proof[0]['tools'][0]['name'] = 'other'
    if rule=='arguments':
        proof[1]['arguments'] = []
    if rule=='search-id':
        proof[-1]['call_id'] = 'another'
    if rule=='input-leak':
        s['body']['followup_prompt_items'] = deepcopy(proof)
    if rule=='tampered-prefix':
        before[0]['content'][0]['text'] = 'edited'
    if rule=='before-id':
        before[0]['id'] = proof[0]['id']
    if rule=='ordinary-conflict':
        (s['body'] if later else s['source']['request'])['input'] = [deepcopy(items[1])]
    if rule in ('changed-choice','inline-choice'):
        definition['tool_choice'] = 'none'
        request = s['body'] if later else s['source']['request']
        if rule == 'inline-choice':
            request['tool_choice'] = 'auto'
        else:
            request.pop('tool_choice',None)
    if rule=='both-targets':
        original = deepcopy(data[-1])
        s['body']['input'][-1] = dict(type=None,id=original['id'])
        s['proof']['stored_items'] = [original]
        s['storedRefs'] = [deepcopy(original)]
    if rule=='collision':
        items[1]['id'] = proof[0]['id'] = before[0]['id']
    if rule=='pending-target':
        proof[1]['call_id'] = proof[2]['call_id'] = 'cvideo'
    if rule=='split-proof':
        s['proof']['stored_items'] = [proof.pop()]
    if rule=='proof-leak':
        s['body']['followupPromptItems'] = deepcopy(proof)
    if rule=='new-id':
        items[2]['id'] = proof[1]['id'] = s['next']['id']
    if rule=='new-call':
        proof[1]['call_id'] = proof[2]['call_id'] = s['next']['call_id']
    if rule=='override':
        s['promptItems'] = dict(items=proof)
    if rule=='page-id':
        data[pos+1]['id'] = 'wrong'
    if rule=='page-output':
        data[pos+3]['output'] = 'other'
    if rule=='page-call':
        data[pos+2]['call_id'] = 'other'
    if rule=='page-declaration':
        data[pos+1]['tools'] = []
    if rule=='page-text':
        data[pos+4]['content'][0]['text'] = 'expanded'
    if rule=='page-swap':
        data[pos+1:pos+3] = reversed(data[pos+1:pos+3])
    if rule in RESUME:
        s['change'] = rule
    limit = s['limit']
    s['pages'] = []
    for i in range(0,len(data),limit):
        page = data[i:i+limit]
        s['pages'].append(dict(object='list',data=page,first_id=page[0]['id'],last_id=page[-1]['id'],
                               has_more=i+limit<len(data)))
    s['calls'] = 1+len(s['pages'])
    s['outcome'] = 'ok' if rule in GOOD else 'invalid'
    return s


def cases():
    history = runpy.run_path(str(PREVIOUS/'history.py'))['cases']()
    return {mode+'/'+stage+'/'+rule:build(history, mode, stage, rule)
            for mode in ('get','key','ok') for stage in ('parent','later')
            for rule in (*GOOD,*PAGE,*BAD,*LATER,*RESUME)
            if (stage=='later' or rule not in (*LATER,*RESUME))
            and (stage=='parent' or rule!='inline') and (mode!='ok' or rule in (*GOOD,*PAGE,*RESUME))
            and (mode=='ok' or rule not in RESUME)}
