"""Exercise numeric fields independently without changing the recorded project tool arguments."""
from copy import deepcopy
from pathlib import Path
import json

SOURCE = Path(__file__).resolve().parent.parent/'serve-tool-stream-20261108/business-01/auto-json.wire'
META = dict(topic='audit')


def example(family):
    record = json.loads(SOURCE.read_bytes())
    record['metadata'] = META.copy()
    choice = record['choices'][0]
    msg = choice['message']
    if family!='tool':
        choice.update(finish_reason='stop',message=dict(role='assistant',content='A'))
        msg = choice['message']
    if family=='audio':
        msg.update(content=None,audio=dict(id='audio_q',transcript='A',data='AQ==',expires_at=42))
    if family=='ledger':
        record['usage'].update(
            prompt_tokens_details=dict(cached_tokens=0,audio_tokens=1,text_tokens=1,
                                       image_tokens=1,cache_write_tokens=1),
            completion_tokens_details=dict(reasoning_tokens=2,audio_tokens=1,text_tokens=1,
                                           accepted_prediction_tokens=1,rejected_prediction_tokens=0),
            q4t_thinking_budget=dict(limit=4,consumed=1,forced_closure_tokens=1),
            q4t_audio_preparation=dict(input_tokens=2,output_tokens=1,audio_tokens=1),
            q4t_audio_synthesis=dict(input_tokens=1,output_tokens=1))
    if family=='moderation':
        report = dict(type='error',code='unavailable',message='retry')
        record.update(moderation=dict(input=report,output=report),
                      q4t_moderation_usage=dict(input_tokens=1,output_tokens=1,model_steps=0))
    if family in ('content','refusal'):
        if family=='refusal':
            msg.update(content=None,refusal='A')
        alt = dict(token='A',bytes=[65],logprob=-0.1234567890123456)
        choice['logprobs'] = dict(content=None,refusal=None)
        choice['logprobs'][family] = [dict(deepcopy(alt),top_logprobs=[alt])]
    return record


def events(body,tool_index):
    choice = body['choices'][0]
    base = {k:body[k] for k in ('id','model','created')}
    base.update(object='chat.completion.chunk')
    def chunk(delta,finish=None,probs=None):
        return dict(base,choices=[dict(index=choice['index'],delta=delta,
                                       finish_reason=finish,logprobs=probs)],usage=None)
    delta = deepcopy(choice['message'])
    del delta['role']
    if delta.get('content') is None:
        del delta['content']
    if 'tool_calls' in delta:
        delta['tool_calls'][0]['index'] = tool_index
    parts = [chunk(dict(role='assistant')),chunk(delta,probs=choice['logprobs']),
             chunk({},choice['finish_reason'])]
    terminal = dict(base,choices=[],usage=body['usage'])
    if 'moderation' in body:
        terminal.update(moderation=body['moderation'],q4t_moderation_usage=body['q4t_moderation_usage'])
    return [*parts,terminal]


def fields(family,body):
    if family=='tool':
        yield ('created',)
        yield ('choices',0,'index')
        yield ('tool_index',)
    if family=='audio':
        yield ('choices',0,'message','audio','expires_at')
    if family=='ledger':
        for key,val in body['usage'].items():
            if isinstance(val,dict):
                for sub in val:
                    yield ('usage',key,sub)
            else:
                yield ('usage',key)
    if family=='moderation':
        for key in body['q4t_moderation_usage']:
            yield ('q4t_moderation_usage',key)
    if family in ('content','refusal'):
        parent = ('choices',0,'logprobs',family,0)
        yield (*parent,'bytes',0)
        yield (*parent,'top_logprobs',0,'bytes',0)


def cases():
    for family in ('tool','audio','ledger','moderation','content','refusal'):
        template = example(family)
        for path in fields(family,template):
            tool = path==('tool_index',)
            body = deepcopy(template)
            if tool:
                value = 0
            else:
                part = body
                for name in path[:-1]:
                    part = part[name]
                value,part[path[-1]] = part[path[-1]],'#number'
            n = str(value)
            rows = [('canonical',n),('decimal',n+'.0'),('exponent',('0' if value==0 else n+'0')+'e-1'),
                    ('rounded',n+'.00000000000000000001'),('fraction',n+'.25'),('boolean','true')]
            if value==0:
                rows.extend([('signed','-0.0'),('large-zero','0e1000001'),('tiny','-1e-400')])
            for variant,token in rows:
                def encode(item):
                    return json.dumps(item,ensure_ascii=False).replace('"#number"',token)
                start = events(body,'#number' if tool else 0)
                raw = ''.join('data: '+encode(e)+'\n\n' for e in start)
                yield '/'.join([family,'.'.join(map(str,path)),variant]),dict(
                    reply=None if tool else encode(body),sse=raw+'data: [DONE]\n\n',id=body['id'],
                    tool=template['choices'][0]['message'].get('tool_calls'),family=family)
