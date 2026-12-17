"""Native append-receipt cases. Use a separate scope for each array."""
def cases():
    result=[]
    def add(case, *items, include=''):
        result.append(dict(case=case, query=('?include%5B%5D='+include if include else ''),body=dict(items=items)))
    call=dict(type='function_call',call_id='one',name='read',arguments='{}')
    output=dict(type='function_call_output',output='794')
    for field, change in [('absent',{}), ('caller-null',dict(caller=None)),
                          ('direct',dict(caller=dict(type='direct'))),
                          ('program',dict(caller=dict(type='program',caller_id='prog')))]:
        add(field, dict(call,**change), dict(output,**change))
        add(field+'-selectors-null',dict(call,**change),
            dict(output,call_id=None,name=None,namespace=None,**change))
    for name,extra in [('id',dict(id=None)),('namespace',dict(namespace=None)),
                       ('status',dict(status=None)),('owner',dict(created_by=None)),
                       ('async',{'async':None})]:
        add('call-null-'+name,dict(call,**extra),output)
        add('result-null-'+name,call,dict(output,**extra))
    add('empty-namespace',dict(call,namespace=None),dict(output,namespace=''))
    add('direct-empty-owner',dict(call,caller=dict(type='direct',caller_id=None)),output)
    add('scope',dict(call,namespace='project'),dict(call,call_id='two',namespace='status'),
        dict(output,namespace='project'),output)
    add('ambiguous',call,dict(call,call_id='two'),output)
    add('wrong-program',dict(call,caller=dict(type='program',caller_id='p')),output)
    add('consumed',call,dict(output,call_id='one'),output)
    add('typed',call,dict(output,output=[dict(type='input_text',text='794')]))
    add('custom',dict(type='custom_tool_call',call_id='two',name='hello',input='Hello'),
        dict(type='custom_tool_call_output',call_id='two',output='world'))
    add('shell',dict(type='shell_call',call_id='sh',action=dict(commands=['echo 42'])),
        dict(type='shell_call_output',call_id='sh',output=[dict(stdout='42',stderr='',
            outcome=dict(type='exit',exit_code=0))]))
    add('discovered',dict(type='additional_tools',role='developer',
           tools=[dict(type='function',name='doc',description='read record',parameters={'type':'object'})]))
    add('search',dict(type='tool_search_call',arguments={},call_id='search'),
        dict(type='tool_search_output',call_id='search',tools=[dict(type='function',name='read')]))
    add('mcp',dict(type='mcp_approval_response',approve=True,approval_request_id='request'))
    add('image-null',dict(type='computer_call_output',call_id='pc',acknowledged_safety_checks=None,
           output=dict(type='computer_screenshot',image_url='https://public.invalid/p.png')))
    for role in ('user','developer','system','assistant'):
        for tag,extra in [('plain',{}),('message',dict(type='message')),('null',dict(type=None)),
                          ('null-status',dict(type='message',status=None))]:
            add(role+'-'+tag,dict(role=role,content='hello',**extra))
    for keep in (False,True):
        add('image-'+str(keep),dict(role='user',content=[dict(type='input_image',detail='auto',
            image_url='https://public.invalid/1.png')]),include='message.input_image.image_url' if keep else '')
        add('text-'+str(keep),dict(type='message',role='assistant',id='msg_a',status='completed',
            content=[dict(type='output_text',text='794',annotations=[],logprobs=None)]),
            include='message.output_text.logprobs' if keep else '')
    return result
