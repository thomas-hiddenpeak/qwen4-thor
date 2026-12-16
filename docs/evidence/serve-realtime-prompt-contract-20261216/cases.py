import json
from pathlib import Path


def cases(root):
    data = json.loads((root/'tools/serve_realtime/prompt_definitions.json').read_bytes())
    for k, v in data.items():
        yield 'production.'+k, v
    for mode in ('responses', 'realtime'):
        def case(request, variables=None):
            return dict(api=mode, request=request, variables=variables or {})
        for prop in ('store','background','conversation','prompt','request_timeout_ms','client_id','id'):
            yield mode+'.invalid.'+prop, case({prop: None})
        for name, value in [('clear',dict(audio=dict(input=dict(noise_reduction=None,transcription=None)))),
                            ('invalid-audio',dict(audio=dict(input=dict(unknown=True)))),
                            ('video',dict(output_modalities=['video'])), ('inf',dict(max_output_tokens='inf')),
                            ('lower',dict(max_output_tokens=1)), ('upper',dict(max_output_tokens=4096)),
                            ('high',dict(max_output_tokens=4097)), ('low',dict(max_output_tokens=0)),
                            ('float',dict(max_output_tokens=2.5)), ('boolean',dict(max_output_tokens=True)),
                            ('none',dict(max_output_tokens=None)), ('string',dict(max_output_tokens='16')),
                            ('temp',dict(temperature=.1)), ('tracing',dict(tracing=None)),
                            ('type',dict(type='realtime')),('wrong-type',dict(type='transcription')),
                            ('valid',dict(instructions='Returns {{key}}',input='abc')),
                            ('text',dict(output_modalities=['text'],parallel_tool_calls=False)),
                            ('empty',{}), ('model', dict(model='qwen3.8-flash-next'))]:
            yield mode+'.'+name, case(value, {'key':'string'} if name=='valid' else {})
        mcp = dict(type='mcp',server_label='docs',server_url='https://example.test/mcp')
        for flag, extra in [('ok',{}),('headers',dict(headers={'X-Test':'fixture'})),
                            ('token',dict(authorization='fixture'))]:
            tool = dict(mcp, **extra)
            for source in ['tools','additional_tools','tool_search_output']:
                item = dict(role='developer') if source=='additional_tools' else dict(call_id='s', execution='client')
                body = dict(tools=[tool]) if source=='tools' else dict(input=[dict(item,type=source,tools=[tool])])
                yield mode+'.'+source+'.'+flag, case(body)
        for kind, key, name in [('shell','environment','container_auto'),('code_interpreter','container','auto')]:
            policy = dict(type='allowlist',allowed_domains=['release.test'],domain_secrets=[
                dict(domain='release.test',name='EXAMPLE',value='dummy')])
            yield mode+'.'+kind+'.private', case(dict(tools=[dict(type=kind,**{
                key:dict(type=name,network_policy=policy)})]))
    for value in ['unknown',None,'','REALTIME',42]:
        yield 'api.'+str(value), dict(api=value,request={},variables={})
    for label,key in [('single','x'),('last-lf','x\n'),('brace','x}'),('space','x y'),('ctrl','x\x7f'),
                      ('wide','参'*21+'x'),('too-wide','参'*22),('hard-space','x\xa0y'),
                      ('full','x'*64),('long','x'*65),('empty','')]:
        yield 'key.'+label, dict(request=dict(instructions='Hello {{'+key+'}}'),variables={key:'string'})
    for n in [64,65]:
        keys = {f'v{i}':'string' for i in range(n)}
        yield 'count.'+str(n), dict(variables=keys,request=dict(input=''.join('{{'+k+'}}' for k in keys)))
    yield 'default', dict(request=dict(input='OK'),variables={})
    yield 'default-inf', dict(request=dict(max_output_tokens='inf'),variables={})
    yield 'default-rt', dict(request=dict(output_modalities=['text']),variables={})
