"""Compare recorded API arguments with native calls needing an object."""
import json


def arguments(source):
    for row in source:
        if row['id'].startswith('history-args-'):
            yield row['id'], json.loads(row['fixture']['raw'])
    samples = {'mapping': '{"a":1}', 'invalid': '{', 'array': '[]',
               'duplicate': '{"a":1,"a":2}', 'escaped-duplicate': '{"a":1,"\\u0061":2}',
               'exact': '{"a":1e100000000000000000000}',
               'nonfinite': '{"a":NaN}', 'lone-surrogate': '{"a":"\\ud800"}'}
    for mode in ('identified', 'legacy', 'flat', 'nested'):
        for name, text in samples.items():
            fn = dict(name='read', arguments=text)
            assistant = dict(role='assistant')
            result = dict(role='tool', content='rejected')
            if mode == 'legacy':
                assistant['function_call'] = fn
                result = dict(role='function', name='read', content='rejected')
            elif mode == 'identified':
                assistant['tool_calls'] = [dict(id='one', type='function', function=fn)]
                result['tool_call_id'] = 'one'
            else:
                assistant['tool_calls'] = [fn if mode == 'flat' else dict(function=fn)]
            yield mode + '/' + name, dict(messages=[assistant, result])
    for label, raw in (
        ('depth64', '{"a":' + '[' * 63 + ']' * 63 + '}'),
        ('depth65', '{"a":' + '[' * 64 + ']' * 64 + '}'),
        ('number16384', '{"a":' + '1' * 16384 + '}'),
        ('number16385', '{"a":' + '1' * 16385 + '}'),
        ('values65537', '{"a":[' + '0,' * 65533 + '0]}'),
        ('values65538', '{"a":[' + '0,' * 65534 + '0]}'),
        ('values65536', '{"a":[' + '0,' * 65532 + '0]}'),
    ):
        yield 'limits/' + label, dict(messages=[dict(role='assistant',
            tool_calls=[dict(name='read', arguments=raw)]), dict(role='tool', content='ok')])
