"""Compare real client entry points against native history and schema budgets."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
CID = 'chatcmpl_budget'


def cases():
    def nested(count, leaf='0'):
        return '{"p":' + '[' * count + leaf + ']' * count + '}'
    def width(count):
        return '{"p":[' + ','.join(['0'] * count) + ']}'
    def keys(count):
        return '{' + ','.join(f'"{i}":0' for i in range(count)) + '}'
    yield 'object', '{}'
    yield 'utf8', r'{"\u597d":"\ud834\udd1e","num":9007199254740993}'
    yield 'empty-64', nested(63, '')
    yield 'empty-65', nested(64, '')
    yield 'leaf-64', nested(63)
    yield 'leaf-65', nested(64)
    yield 'mapping-64', nested(62, '{}')
    yield 'mapping-65', nested(63, '{}')
    yield 'values-65536', width(65533)
    yield 'values-65537', width(65534)
    yield 'values-65538', width(65535)
    yield 'keys-65535', keys(32767)
    yield 'keys-65537', keys(32768)
    yield 'escaped-key', r'{"\ud800":0}'
    yield 'escaped-value', r'{"s":"\udc00"}'
    yield 'escaped-nested', r'{"v":[{"s":"\ud800"}]}'
    yield 'duplicate', r'{"a":1,"\u0061":2}'
    yield 'array', '[]'
    yield 'text', 'bad args'
    yield 'unknown-escape', r'{"a":"\q"}'
    yield 'short-escape', r'{"\u0":1}'
    yield 'raw-control', '{"a":"\n"}'
    yield 'truncated', '{"a":'
    yield 'unpaired-in-text', r'{"a":"\\ud800"}'
    yield 'over-structured-cap', '{"s":"' + 'x' * 1048576 + '"}'


def fixture(label, raw, shape):
    function = {'name': 'read', 'arguments': raw}
    call = dict(id='c', type='function', function=function)
    actual = dict(role='assistant', content=None, tool_calls=[call])
    stored = [actual, dict(role='tool', tool_call_id='c', content='failure')]
    if shape != 'identified':
        saved = function if shape == 'flat' else dict(type='function', function=function)
        stored = [dict(actual, tool_calls=[saved]), dict(role='tool', content='failure')]
    pages = []
    for i, msg in enumerate(stored):
        mid = 'chatmsg_' + hashlib.sha256(f'{CID}:{i}'.encode()).hexdigest()
        row = dict(msg, id=mid, content_parts=None, name=None)
        pages.append(dict(object='list', data=[row], first_id=mid, last_id=mid, has_more=i == 0))
    return dict(key=label + '/' + shape, messages=stored, pages=pages, id=CID,
                result=dict(message=actual, finish_reason='tool_calls'))


def run_python(client, case):
    def ok(action):
        try:
            action()
            return True
        except client.ProtocolError:
            return False
    result = client.Completion('budget', 'qwen3.8-flash-next', usage=None, **case['result'])
    callbacks = []
    def restore():
        history = client.restore_stored_messages(CID, case['pages'], expected_count=2)
        assert history == case['messages']
    def prepare():
        client.prepare_tool_calls(result, {'read': lambda args: callbacks.append(1)})
    saved = ok(restore)
    ready = ok(prepare)
    return [saved, ready, len(callbacks)]


def compare(root, probe):
    sys.path.insert(0, str(root))
    import chat_client as client
    samples = [fixture(label, raw, shape) for label, raw in cases()
               for shape in ('flat', 'nested', 'identified')]
    def feed(args, rows):
        return subprocess.run(args, input=''.join(json.dumps(x) + '\n' for x in rows),
                              check=True, text=True, capture_output=True, timeout=60).stdout.splitlines()
    native = feed([probe], [s['messages'] for s in samples])
    node = feed(['node', HERE/'comparison.mjs', root/'js/chat_client.mjs'], samples)
    out = {}
    for item, cpp, js in zip(samples, native, node, strict=True):
        keep, executable = cpp.split()
        assert keep in ('keep', 'reject') and executable in ('object', 'invalid')
        expect = [keep == 'keep', executable == 'object', int(executable == 'object')]
        out[item['key']] = dict(native=expect, python=run_python(client, item), node=json.loads(js))
    return out


if __name__ == '__main__':
    res = compare(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
    Path(sys.argv[3]).write_text(json.dumps(res, indent=2)+'\n')
    print(len(res), 'differential cases')
    for name in ('python', 'node'):
        diff = [k for k, v in res.items() if v[name] != v['native']]
        print(name, len(diff), sorted({k.split('/')[0] for k in diff}))
