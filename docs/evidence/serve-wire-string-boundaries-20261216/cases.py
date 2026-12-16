"""String-valued request controls and content, grouped by native contract."""
import json

HEX = 'a' * 64
MODEL = 'qwen3.8-flash-next'


def scenarios():
    chat = dict(messages=[dict(role='user', content='question')])
    completion = dict(prompt='question', model=MODEL)
    pair = dict(request_id='client-A_3', cancel_token=HEX)
    for kind, base in [('chat', chat), ('completion', completion), ('cancel', {})]:
        for field in pair:
            yield kind, field, pair[field], lambda value: {**base, **pair, field: value}
        if kind != 'cancel':
            yield kind, 'logit_bias', '13', lambda value: dict(base, logit_bias={value: -1})
    yield 'completion', 'model', MODEL, lambda value: dict(completion, model=value)
    for field in ['session_id', 'prefix_cache_scope']:
        yield 'chat', field, HEX, lambda value: {**chat, field: value}
    yield 'chat', 'function', 'read', lambda name: dict(chat, tools=[
        dict(type='function', function=dict(name=name))])
    yield 'chat', 'custom', 'read', lambda name: dict(chat, tools=[
        dict(type='custom', custom=dict(name=name))])
    yield 'chat', 'legacy', 'read', lambda name: dict(chat, functions=[dict(name=name)])
    yield 'chat', 'schema', 'read', lambda name: dict(chat, response_format=dict(
        type='json_schema', json_schema=dict(name=name, schema=dict(type='object',
        properties={}, required=[], additionalProperties=False))))
    def message(**properties):
        return dict(messages=chat['messages'] + [dict(role='assistant', **properties)])
    yield 'chat', 'history', 'read', lambda name: message(tool_calls=[
        dict(function=dict(name=name, arguments='{}'))])
    yield 'chat', 'citation', 'https://example.invalid/source', lambda url: message(
        content='ok', annotations=[dict(type='url_citation',
            url_citation=dict(title='label', url=url, start_index=0, end_index=2))])
    yield 'chat', 'text', 'a', lambda value: message(content=value)
    yield 'chat', 'arbitrary-argument', '{}', lambda value: message(
        tool_calls=[dict(function=dict(name='call', arguments=value))])


def cases():
    for kind, field, value, build in scenarios():
        for variant, suffix in [('base', ''), ('lf', '\n'), ('crlf', '\r\n'), ('lf-lf', '\n\n')]:
            body = build(value + suffix)
            yield f'{kind}.{field}.{variant}', kind, body
            if kind == 'chat':
                yield f'preflight.{field}.{variant}', 'preflight', dict(request=body)


def requests():
    return ''.join(json.dumps(dict(kind=kind, token_vocab=300000, session_cache=True, prefix_cache=True,
                                   raw=json.dumps(body))) + '\n' for _, kind, body in cases()).encode()


def pieces():
    for field, value in [('file_id', 'file_a-2'), ('filename', '项目资料.pdf'), ('after', 'msg_2')]:
        for name, suffix in [('base', ''), ('lf', '\n'), ('crlf', '\r\n'), ('lf-lf', '\n\n'), ('nul', '\0'),
                             ('del', '\x7f'), ('utf8', '答')]:
            if field == 'after':
                row = dict(after=value+suffix)
            else:
                part = dict(type='file', file={'file_id': 'file_1', field: value+suffix})
                row = dict(part=part)
            yield field + '.' + name, row


def extras():
    for kind in ('chat', 'preflight', 'response', 'completion', 'cancel'):
        if kind == 'response':
            prefix = dict(input='q')
        elif kind in ('chat', 'preflight'):
            prefix = dict(messages=[dict(role='user', content='q')])
        elif kind == 'completion':
            prefix = dict(prompt='q', model=MODEL)
        else:
            prefix = {}
        def sample(**fields):
            body = {**prefix, **fields}
            return dict(request=body) if kind == 'preflight' else body
        ids = [('reserved-chat', 'chatcmpl-auto-33'), ('reserved-completion', 'cmpl-auto-33'),
               ('not-reserved', 'chatcmpl-other-3'), ('id-limit', 'x'*128),
               ('long-id', 'x'*129), ('colon', 'client:A'), ('underscore', '_')]
        if kind == 'response':
            ids += [('lf', 'client\n'), ('token-lf', 'token'), ('token-upper', 'upper')]
        for key, val in ids:
            token = {'token-lf': HEX+'\n', 'token-upper': HEX.upper()}.get(key, HEX)
            yield f'{kind}.{key}', kind, sample(request_id=val, cancel_token=token)
        if kind == 'cancel':
            continue
        for key, model in [('model-lf', MODEL+'\n'), ('model-space', MODEL+' '), ('model-empty', ''),
                           ('model-ctrl', MODEL+'\x7f'), ('model-base', MODEL),
                           ('model-256', 'x'*256), ('model-257', 'x'*257), ('model-utf8', '测'*85),
                           ('model-long-utf8', '测'*86)]:
            if kind == 'completion' and key in ('model-lf', 'model-base'):
                continue
            yield f'{kind}.{key}', kind, sample(model=model)


def extra_requests(kind):
    subset = [(k, mode, body) for k,mode,body in extras() if (mode=='response') == (kind=='response')]
    def wrap(mode, body):
        if mode == 'response':
            return body
        return dict(kind=mode,raw=json.dumps(body),model_aliases=['x'*256,'测'*85])
    return ''.join(json.dumps(wrap(mode, body))+'\n' for _,mode,body in subset).encode()
