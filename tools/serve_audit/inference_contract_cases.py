"""Review the raw HTTP contract, the SDK exception, and typed stream completion together."""
VERSIONS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
ERRORS = {
    'chat_temperature': ('chat',400,'BadRequestError','invalid_request','temperature'),
    'responses_metadata': ('responses',400,'BadRequestError','invalid_request','metadata["field.with[0]"]'),
    'responses_model': ('responses',404,'NotFoundError','model_not_found','model'),
}

def cases(model, sdk):
    messages = [dict(role='user', content='Compute 17 plus 25. Reply only with the number.')]
    requested = [
        dict(name='chat_temperature',api='chat',body=dict(model=model,messages=messages,temperature=-1,stream=True)),
        dict(name='responses_metadata',api='responses',body=dict(model=model,input='test',metadata={'field.with[0]': 17})),
        dict(name='responses_model',api='responses',body=dict(model='q4t-unknown-sdk-contract-model',input='test',stream=True))]
    requested.append(dict(name='chat_stream',api='chat',body=dict(model=model,messages=messages,
                              temperature=0,max_completion_tokens=24,enable_thinking=False,stream=True)))
    return requested

def check(condition, message):
    if not condition: raise ValueError(message)

def verify(result, sdk, model):
    expected = cases(model,sdk)
    check(sdk in VERSIONS and sdk == result['language']+'-'+result['version'], 'unexpected SDK version')
    check(len(result['captures'])==len(result['outcomes'])==len(expected),'unaccounted HTTP request')
    ids=set()
    for test, wire, observed in zip(expected,result['captures'],result['outcomes'],strict=True):
        name=test['name']; route='/v1/chat/completions' if test['api']=='chat' else '/v1/responses'
        trace=wire['request_id']
        check(isinstance(trace,str) and bool(trace.strip()) and trace not in ids,'missing or reused request ID')
        ids.add(trace)
        check(wire['method']=='POST' and wire['path']==route and observed['name']==name,'wrong request identity')
        if name=='chat_stream':
            check(wire['status']==200 and wire['content_type']=='text/event-stream' and 'error' not in wire,
                  'wrong successful stream framing')
            check(observed['chunks']>=2 and observed['finish']==['stop'] and observed['text'].strip()=='42'
                  and len(observed['ids'])==1 and bool(observed['ids'][0]),'incomplete streamed answer')
            continue
        _,status,kind,code,param=ERRORS[name];error=wire['error']
        check(wire['status']==observed['status']==status and wire['content_type']=='application/json',
              'invalid request did not terminate as a JSON HTTP error')
        check(observed['kind']==kind and observed['request_id']==trace,'SDK exception or request ID differs')
        check(error.get('type')==observed['type']=='invalid_request_error' and
              error.get('code')==observed['code']==code and error.get('param')==observed['param']==param and
              isinstance(error.get('message'),str) and bool(error['message'].strip()),'error envelope differs')
    return ids
