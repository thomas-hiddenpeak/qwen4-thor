"""A native Thor metadata update and variations in individual wire fields."""
from copy import deepcopy
import gzip
import json
from pathlib import Path


def fixtures():
    history = Path('docs/evidence/serve-chat-history-guard-20261217')
    wire = json.load(gzip.open(history/'wire.json.gz'))
    reqs = json.load(gzip.open(history/'requests.json.gz'))
    path = next(r['path'] for r in reqs if r['name']=='lookup-a')
    plain = path.split('?')[0]
    reply = json.loads(wire['lookup-a.wire'])
    body = json.loads(wire['edit-a.request'])
    assert json.loads(wire['lookup-a.request'])==dict(body,q4t_replay_only=True)
    choice = reply['choices'][0]
    msg = choice['message']
    usage = reply['usage']
    rows = []

    def add(name, valid=False, resource=None, target=path, **changes):
        rows.append(dict(name=name, body=deepcopy(body), target=target, key='key-a',
                         reply=dict(resource or reply,**changes), expected=valid))

    def option(name, valid=False, **fields):
        add(name,valid,choices=[dict(choice,**fields)])

    def message(name, valid=False, **fields):
        option(name,valid,message=dict(msg,**fields))

    add('thor', True)
    add('plain-target', True, target=plain)
    add('unordered', True, choices=[dict(choice,index=1),choice])
    add('forward-envelope', True, extension={'owner':'test'})
    option('truncated',True,finish_reason='length')
    option('filtered',True,finish_reason='content_filter')
    message('refusal',True,content=None,refusal='unavailable')
    message('reasoning',True,reasoning_content='a')
    message('empty-text',True,content='')
    name = dict(name='lookup',arguments='{"record":"release"}')
    call = dict(type='function',id='call_1',function=name)
    custom = dict(type='custom',id='call_2',custom=dict(name='lookup',input='release'))
    def tools(name, calls, valid=False, finish='tool_calls', **fields):
        option(name,valid,finish_reason=finish,message=dict(role='assistant',content=None,tool_calls=calls,**fields))

    tools('tool', [call], True)
    tools('mixed-tools', [call,custom], True)
    tools('partial-arguments', [dict(call,function=dict(name,arguments='{'))], True, 'length')
    tools('raw-arguments', [dict(call,function=dict(name,arguments='{'))], True)
    option('legacy',True,finish_reason='function_call',message=dict(role='assistant',content=None,function_call=name))
    add('missing-model',resource={k:v for k,v in reply.items() if k!='model'})
    add('blank-model',model='')
    add('wrong-model-type',model=12)
    add('wrong-tier',service_tier='wrong')
    add('unexpected-error',error={'message':'not a completion'})
    add('missing-usage',resource={k:v for k,v in reply.items() if k!='usage'})
    add('null-usage',usage=None)
    add('bad-total',usage=dict(usage,total_tokens=3))
    add('negative-tokens',usage=dict(usage,prompt_tokens=-1,total_tokens=2))
    add('boolean-count',usage=dict(usage,prompt_tokens=True,total_tokens=4))
    add('unpaired-moderation',q4t_moderation_usage={})
    add('bad-logprobs',choices=[dict(choice,logprobs={'content':3})])
    add('empty-choice',choices=[{}])
    add('nonobject-choice',choices=[None])
    add('too-many',choices=[dict(choice,index=i) for i in range(129)])
    add('duplicate-indices',choices=[choice,choice])
    add('invalid-second',choices=[choice,{'index':1}])
    option('offset', index=1)
    option('boolean-index',index=False)
    option('fraction', index=0.5)
    option('unknown-finish',finish_reason='failed')
    option('null-finish',finish_reason=None)
    option('tool-finish',finish_reason='tool_calls')
    option('legacy-finish',finish_reason='function_call')
    option('missing-message',message=None)
    option('empty-message',message={})
    option('no-content',message=dict(role='assistant'))
    message('user',role='user')
    message('array-text',content=[])
    message('both-reasoning',reasoning='b',reasoning_content='a')
    message('bad-refusal',refusal=123)
    message('bad-audio',audio={})
    message('bad-annotations',annotations=[None])
    tools('tool-with-stop',[call],finish='stop')
    tools('duplicate-call-id',[call,call])
    tools('missing-arguments',[dict(call,function=dict(name='lookup'))])
    tools('wrong-argument-type',[dict(call,function=dict(name,arguments={}))])
    tools('unsafe-refusal',[call],refusal='No')
    add('wrong-id',id='another')
    add('bad-metadata',metadata={})
    add('no-choices',choices=[])
    add('wrong-object',object='conversation')
    add('bool-time',created=True)
    caps=dict(application_state=dict(stored_write_receipts=dict(header='Idempotency-Key',
        match='same_client_key_target_and_body', lookup_field='q4t_replay_only',lookup_value=True,
        missing_receipt='stored_write_outcome_unknown',post_paths=['/v1/chat/completions/{completion_id}'])),
        stored_chat=dict(history=dict(query='q4t_history_id',mismatch='stored_chat_history_changed',
                                      operations=['metadata_update'])))
    return dict(rows=rows,writes=caps)
