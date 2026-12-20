"""Native parser matrix with one raw input or an unparsed message array."""



def bodies():
    text = 'Reply with the project revision.\n'
    fn = dict(name='get_record',parameters=dict(type='object',properties={}))
    tool = dict(type='function',function=fn)
    formats = [ {},dict(parse_response=None),dict(parse_response=True),dict(parse_response=False),
        dict(parse_response=0),dict(parse_response='false'),
        dict(tools=[]),dict(tools=None),dict(tools=[tool]),dict(tools=[dict(tool,function=dict(fn,strict=True))]),
        dict(tools=[dict(type='custom',custom=dict(name='custom'))]),
        dict(tool_choice=None),dict(tool_choice='none'),dict(tool_choice='auto'),
        dict(functions=[fn]),dict(functions=None),dict(function_call='auto'),dict(function_call=None),
        dict(parallel_tool_calls=False),dict(parallel_tool_calls=None),
        dict(response_format=None),dict(response_format=dict(type='text')),dict(response_format=dict(type='json_object')),
        dict(include_reasoning=False),dict(include_reasoning=None),dict(thinking_token_budget=None),
        dict(thinking_token_budget=0),dict(reasoning_field='reasoning'),dict(reasoning_field=None),
        dict(enable_thinking=True),dict(enable_thinking=False),dict(reasoning_effort='low'),
        dict(chat_template_kwargs=dict(enable_thinking=False)),
        dict(n=2),dict(logprobs=True),dict(modalities=['text']),dict(audio=None),
        dict(modalities=['text','audio'],audio=dict(voice='alloy',format='wav')),
        dict(prediction=dict(type='content',content='42')),dict(service_tier='auto'),dict(stream=True),
        dict(response_format=dict(type='json_schema',json_schema=dict(name='a',schema=dict(type='object'))))]
    for mode in ('prompt','unparsed'):
        base = dict(prompt=text) if mode=='prompt' else dict(messages=[dict(role='user',content=text)],parse_response=False)
        for i,opt in enumerate(formats):
            yield mode+'-'+str(i),dict(model='qwen3.8-flash-next',store=True,**(base|opt))

    for i,opts in enumerate([
        {}, dict(prompt=''), dict(prompt=None), dict(prompt=1), dict(prompt=[]),
        dict(messages=None), dict(messages=[]), dict(messages=False),
        dict(prompt=text,messages=None), dict(prompt=None,messages=[]),
        dict(prompt=text,messages=[dict(role='user',content='q')]),
        dict(prompt=text,verbosity=None),dict(prompt=text,preserve_thinking=False),
        dict(prompt=text, add_vision_id=False),dict(prompt=text,chat_template_kwargs=None),
        dict(prompt='  '),dict(prompt=text,thinking_token_budget=None,response_format=dict(type='text')),
    ]):
        yield f'selector-{i}', dict(model='qwen3.8-flash-next',store=True,**opts)
