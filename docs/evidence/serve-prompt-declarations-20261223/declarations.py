"""Replay captured video tool outputs with known, synthetic declaration order."""
from copy import deepcopy
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / 'serve-followup-prompt-20261223'
RULES = ('ordinary','default','custom','explicit','cleared','no-tool','other-family',
         'extra','extra-custom','before-extra','after-extra','after-family','bad-schema',
         'changed-extra','wrong-role','wrong-version','late','late-conflict','template-role',
         'extra-parameter','extra-arguments','drop-extra','extra-page','late-invalid','overridden-arguments','overridden-family')


def make(original, rule):
    row = deepcopy(original)
    source = row['source']
    request, resource = source['request'], source['resource']
    template = row['pv']['definition']['request']
    later = row['fv']['definition']['request']
    before = row['before']['items']
    actual = [item for page in row['pages'] for item in page['data']][len(before):]
    decl = request['input'].pop(0)
    saved = before.pop(1)
    assert saved == decl and decl['type'] == 'additional_tools'
    tools = deepcopy(decl['tools'])
    custom = dict(type='custom', name='version')
    wrong = deepcopy(tools[0])
    wrong['output_schema']['properties']['rev']['type'] = 'string'
    if rule in ('custom','extra-custom','after-family'):
        call = resource['output'][0]
        assert call.pop('arguments') == '{}'
        call.update(type='custom_tool_call',input='version')
        before[-2] = deepcopy(call)
        for item in (row['body']['input'][-1], actual[-1]):
            assert item['call_id'] == 'cversion'
            item['type'] = 'custom_tool_call_output'
        tools[0] = custom

    del request['tools']
    template['tools'] = deepcopy(tools)
    if rule in ('explicit','cleared'):
        template['tools'][0] = wrong
        request['tools'] = [] if rule == 'cleared' else tools
    if rule == 'no-tool':
        del template['tools']
        resource['tools'] = deepcopy(tools)
    if rule == 'other-family':
        template['tools'][0] = custom
    if rule == 'bad-schema':
        template['tools'][0] = wrong
    if rule == 'wrong-version':
        resource['prompt']['version'] = '6'
    if rule == 'ordinary':
        request['tools'] = template.pop('tools')
    if rule in ('extra','extra-custom','before-extra','after-extra','after-family','changed-extra',
                'wrong-role','template-role','extra-parameter','extra-arguments','drop-extra','extra-page','overridden-arguments','overridden-family'):
        decl['tools'] = deepcopy(tools)
        decl.pop('id')
        if rule in ('after-extra', 'after-family'):
            decl['tools'][0] = wrong
            request['input'].insert(0,dict(type='additional_tools',role='developer',tools=deepcopy(tools)))
            before.insert(1,dict(request['input'][0],id='item_later_declarations'))
        if rule == 'overridden-arguments':
            first = deepcopy(tools[0])
            first['parameters'].update(required=['old'],properties=dict(old=dict(type='string')))
            request['tools'] = [first]
        if rule == 'overridden-family':
            request['tools'] = [custom]
        if rule == 'template-role':
            decl['role'] = 'user'
        if rule == 'extra-parameter':
            decl['tools'][1].pop('strict')
            decl['tools'][1].pop('parameters')
        template['input'] = [dict(role='user',content=template['input']),decl]
        template['tools'] = [wrong] if rule == 'before-extra' else []
        public = dict(deepcopy(decl),id=saved['id'])
        if rule == 'extra-parameter':
            public['tools'][1].update(strict=None,parameters=None)
        before.insert(1,public)
        if rule == 'changed-extra':
            before[1]['tools'][0] = wrong
        if rule == 'wrong-role':
            before[1]['role'] = 'user'
        if rule == 'extra-arguments':
            resource['output'][0]['arguments'] = before[-2]['arguments'] = '{"unexpected":true}'
    if rule.startswith('late'):
        # The later declaration cannot change the pending call's output schema.
        late = dict(type='additional_tools',role='developer',tools=[wrong])
        later['input'].append(late)
        actual.insert(1,dict(deepcopy(late),id='item_new_decl'))
        if rule == 'late-conflict':
            actual[1]['tools'][0] = deepcopy(tools[0])
        if rule == 'late-invalid':
            invalid = '{"rev":"794"}'
            actual[-1]['output'] = row['body']['input'][-1]['output'] = source['results']['cversion'] = invalid
    data = deepcopy(before)+actual
    if rule == 'extra-page':
        data[1]['tools'][0] = wrong
    if rule == 'drop-extra':
        data.pop(1)
    row['pages'] = []
    limit = row['limit']
    for i in range(0, len(data), limit):
        page = data[i:i+limit]
        row['pages'].append(dict(object='list', data=page, first_id=page[0]['id'],
                                 last_id=page[-1]['id'], has_more=i+limit < len(data)))
    row['budget'] = 10
    row['calls'] = 1 + len(row['pages'])
    if rule in ('ordinary','default','custom','explicit','extra','extra-custom','before-extra',
                'after-extra','after-family','late','extra-parameter','overridden-arguments','overridden-family'):
        return row
    row['outcome'] = 'invalid'
    row['calls'] = {'extra-page':2,'drop-extra':2,'late-conflict':4}.get(rule,0)
    return row


def cases():
    current = runpy.run_path(str(PREVIOUS/'cases.py'))['cases']()
    return {mode+'/'+rule:make(current['video/'+mode+'/correct'],rule)
            for mode in ('get','key','ok') for rule in RULES
            if mode != 'ok' or rule in ('ordinary','default','custom','explicit','extra','extra-custom',
                                       'before-extra','after-extra','after-family','late','extra-parameter',
                                       'extra-page','late-conflict','drop-extra','overridden-arguments','overridden-family')}
