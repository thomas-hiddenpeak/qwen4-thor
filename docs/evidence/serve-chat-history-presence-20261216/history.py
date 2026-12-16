"""Chat history at the six SDK request boundaries."""
from copy import deepcopy


def cases():
    model='qwen3.8-flash-next'
    user=dict(role='user',content='Read the current version.')
    last=dict(role='user',content='What was it?')
    fn=dict(name='version',arguments='{}')
    modern=dict(type='function',id='call_1',function=fn)
    custom=dict(type='custom',id='call_2',custom=dict(name='version',input='project'))
    tool=lambda tag:dict(role='tool',tool_call_id=tag,content='790')
    histories={
        'plain':[dict(role='assistant',content='790')],
        'textarray':[dict(role='assistant',content=[dict(type='text',text='790')])],
        'refusal':[dict(role='assistant',refusal='denied')],
        'mixed':[dict(role='assistant',content=[dict(type='text',text='Note'),dict(type='refusal',refusal='denied')])],
        'modern':[dict(role='assistant',tool_calls=[modern]),tool('call_1')],
        'custom':[dict(role='assistant',tool_calls=[custom]),tool('call_2')],
        'parallel':[dict(role='assistant',tool_calls=[modern,custom]),tool('call_2'),tool('call_1')],
        'legacy':[dict(role='assistant',function_call=fn),dict(role='function',name='version',content='790')],
    }
    for name,messages in histories.items():
        base=dict(model=model,messages=[user,*messages,last])
        yield name+'/base',base
        for field in ('name','audio','content','reasoning','reasoning_content','tool_calls','annotations','refusal','function_call'):
            if field in messages[0]:continue
            req=deepcopy(base)
            req['messages'][1][field]=None
            yield name+'/'+field,req
        if len(messages)>1:
            for field in ('name','content','annotations','audio','tool_call_id'):
                req=deepcopy(base)
                req['messages'][2][field]=None
                yield name+'/result-'+field,req


def extra():
    base=dict(cases())
    for role in ('user','developer','system'):
        r=dict(model='qwen3.8-flash-next',messages=[dict(role=role,content='version'),dict(role='user',content='Read')])
        yield role+'/base',r
        for field in ('name','audio','annotations','content','refusal','tool_calls'):
            b=deepcopy(r);b['messages'][0][field]=None
            yield role+'/'+field,b
    for mode in ('modern','custom','legacy','parallel'):
        req=base[mode+'/base']
        for field in ('content','name' if mode=='legacy' else 'tool_call_id'):
            u=deepcopy(req)
            del u['messages'][2][field]
            yield mode+'/omit-result-'+field,u
        path=['function_call'] if mode=='legacy' else ['tool_calls',0]
        entries=[['name'],['arguments']] if mode=='legacy' else [
            ['type'],['id'],['custom' if mode=='custom' else 'function'],
            ['custom' if mode=='custom' else 'function','name'],
            ['custom','input'] if mode=='custom' else ['function','arguments']]
        for keys in entries:
            for operation in ('omit','null'):
                b=deepcopy(req)
                target=b['messages'][1]
                for key in path+keys[:-1]:
                    target=target[key]
                if operation=='omit':del target[keys[-1]]
                else:target[keys[-1]]=None
                yield mode+'/'+operation+'-'+'.'.join(keys),b
    for label,field in [('empty',''),('text','790x')]:
        req=deepcopy(base['legacy/base']);req['messages'][2]['content']=field
        yield 'legacy/result-'+label,req


def joins(source):
    old = source['legacy/base']
    modern = source['modern/base']
    parallel = source['parallel/base']

    def changed(body, edit):
        result = deepcopy(body)
        edit(result['messages'])
        return result
    # Each payload is built independently. Same IDs can be reused in later turns.
    yield 'join/foreign', changed(modern, lambda m: m[2].update(tool_call_id='other'))
    yield 'join/duplicate-result', changed(parallel, lambda m: m[3].update(tool_call_id='call_2'))
    yield 'join/duplicate-call', changed(parallel, lambda m: m[1]['tool_calls'][1].update(id='call_1'))
    yield 'join/orphan', changed(modern, lambda m: m.pop(1))
    yield 'join/missing', changed(parallel, lambda m: m.pop(3))
    yield 'join/late', changed(modern, lambda m: m.insert(2,dict(role='user', content='again')))
    yield 'join/extra', changed(modern, lambda m: m.insert(3,dict(role='tool',content='extra')))
    yield 'join/second-turn', changed(modern, lambda m: m.extend(deepcopy(m[1:])))
    yield 'join/ordered', changed(parallel, lambda m: m.__setitem__(slice(2,4),m[3:1:-1]))
    yield 'join/legacy-wrong-name', changed(old, lambda m: m[2].update(name='other'))
    yield 'join/legacy-orphan', changed(old, lambda m: m.pop(1))
    yield 'join/legacy-late', changed(old, lambda m: m.insert(2,dict(role='user',content='again')))
    yield 'join/legacy-missing', changed(old, lambda m: m.__delitem__(slice(2,None)))
    yield 'join/legacy-extra', changed(old, lambda m: m.insert(3,dict(role='tool',content='extra')))
    yield 'join/legacy-empty-list', changed(old, lambda m: m[1].update(tool_calls=[]))
    anon = changed(modern, lambda m: m[1]['tool_calls'][0].pop('id'))
    anon['messages'][2].pop('tool_call_id')
    yield 'join/anon', anon
    yield 'join/anon-many', changed(anon, lambda m: m.insert(2,dict(role='tool', content='first')))
    yield 'join/anon-then-id', changed(anon, lambda m: m.extend(deepcopy(parallel['messages'][1:])))
    yield 'join/id-then-anon', changed(parallel, lambda m: m.extend(deepcopy(anon['messages'][1:])))
    yield 'join/legacy-then-id', changed(old, lambda m: m.extend(deepcopy(modern['messages'][1:])))
    yield 'join/legacy-null', changed(old, lambda m: m[1].update(tool_calls=None))
    yield 'join/opaque', changed(modern, lambda m: m[1]['tool_calls'][0]['function'].update(arguments='{'))


def requests():
    rows = dict(cases())
    rows.update(extra())
    rows.update(joins(rows))
    return rows
