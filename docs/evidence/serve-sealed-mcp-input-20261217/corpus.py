"""Compare legacy and canonical MCP errors in a compaction prefix."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
WORK = ROOT / 'build' / HERE.name
DISK = WORK.parent/'serve-invocation-type-20261217/disk'
PIN = HERE.parent/'serve-invocation-type-20261217/unit.json.gz'
ORIGIN = HERE.parent/'serve-recovered-item-identity-20261217/results.json.gz'
sys.path.insert(0, str(ROOT))


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def identity(value):
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def examples():
    call, seal = read(ORIGIN)['native']['records']['seal']['body']['items']
    current = dict(call, error=json.loads(call['error']))
    other = dict(call, id='m3')
    again = dict(seal, id='other', encrypted_content='q4tc1:other:q4t1:sample')
    message = dict(role='user', content='recheck')
    yield 'legacy', [call, seal]
    yield 'canonical', [current, seal]
    yield 'canonical-only', [current]
    yield 'ordinary', [call]
    yield 'after', [seal, call]
    yield 'between', [again, call, seal]
    yield 'mixed', [other, seal, call]
    yield 'both', [other, seal, call, again]
    yield 'many', [other, call, message, seal]
    yield 'wrong-status', [dict(call, status='completed'), seal]
    yield 'order', [message, call, message, seal]
    yield 'single-seal', [seal]
    yield 'wrong-kind', [call, dict(type='reasoning', id='rs', summary=[], encrypted_content='opaque')]
    yield 'empty-seal', [call, dict(seal, encrypted_content='')]
    yield 'canonical-null', [dict(call, error=None), seal]
    yield 'no-id', [dict(call, id=None), seal]
    yield 'optional', [dict(call, output=None), seal]
    yield 'null-status', [dict(call, status=None), seal]
    yield 'nested', [dict(call, error=json.dumps(dict(type='mcp_tool_execution_error',
                                                     content=dict(approve=False, labels=['a', 1])))), seal]
    yield 'schema-limit', [call, *[message]*18, seal]
    yield 'over-limit', [call, *[message]*19, seal]
    for name, raw in [
            ('non-json', 'bad json'), ('duplicate', '{"type":"bad","type":"mcp_tool_execution_error","content":{}}'),
            ('nested-duplicate', '{"type":"mcp_tool_execution_error","content":{"key":1,"key":2}}'),
            ('unknown', '{"type":"unknown"}'), ('array', '[]'), ('null', 'null'), ('string', '"error"'),
            ('empty', '{}'), ('unpaired', r'{"type":"mcp_tool_execution_error","content":"\ud800"}'),
            ('non-finite', '{"type":"mcp_protocol_error","code":NaN,"message":"bad"}'),
            ('empty-content', '{"type":"mcp_tool_execution_error"}'),
            ('extra', '{"type":"mcp_tool_execution_error","content":{},"other":1}'),
            ('protocol', '{"type":"mcp_protocol_error","code":-32000,"message":"denied"}'),
            ('http', '{"type":"http_error","code":403,"message":"拒绝"}'),
            ('wrong-code', '{"type":"http_error","code":true,"message":"denied"}'),
            ('string-code', '{"type":"http_error","code":"403","message":"denied"}'),
            ('wrong-message', '{"type":"http_error","code":403,"message":false}'),
            ('wrong-type', '{"type":true,"content":{}}'),
            ('scalar', '{"type":"mcp_tool_execution_error","content":"denied"}'),
            ('null-content', '{"type":"mcp_tool_execution_error","content":null}'),
            ('storage-ok', '{"type":"mcp_tool_execution_error","content":' + '['*60+'0'+']'*60+'}'),
            ('storage', '{"type":"mcp_tool_execution_error","content":' + '['*61+'0'+']'*61+'}'),
            ('nodes-ok', '{"type":"mcp_tool_execution_error","content":['+'0,'*65530+'0]}'),
            ('long-key', '{"type":"mcp_tool_execution_error","content":{"'+'a'*4097+'":0}}'),
            ('deep-ok', '{"type":"mcp_tool_execution_error","content":' + '['*63+'0'+']'*63+'}'),
            ('deep', '{"type":"mcp_tool_execution_error","content":' + '['*64+'0'+']'*64+'}'),
            ('tokens', '{"type":"mcp_tool_execution_error","content":['+'0,'*65531+'0]}'),
            ('too-many', '{"type":"mcp_tool_execution_error","content":['+'0,'*65532+'0]}')]:
        yield name, [dict(call, error=raw), seal]


def resolve():
    exe = WORK/'resolve'
    assert sha256(exe.read_bytes()).hexdigest() == json.loads((WORK/'link.json').read_bytes())['probe']
    rows = {}
    with tempfile.TemporaryDirectory(dir=WORK) as tmp, subprocess.Popen(
            [exe, Path(tmp)/'objects'], stdin=-1, stdout=-1, text=True) as proc:
        for name, items in examples():
            print(json.dumps(items), file=proc.stdin, flush=True)
            for mode in ('plain','agent'):
                row = json.loads(proc.stdout.readline())
                row['items'] = identity(items)
                row['errors'] = list(map(identity, row['errors']))
                rows[mode+'/'+name] = row
        proc.stdin.close()
        assert proc.wait(timeout=10) == 0
    return rows


def native(selected=()):
    assert sha256(DISK.read_bytes()).hexdigest() == read(PIN)['link']['disk_sha256']
    results = {}
    with tempfile.TemporaryDirectory(dir=WORK) as tmp, subprocess.Popen(
            [DISK, Path(tmp)/'objects'], stdin=-1, stdout=-1, text=True) as proc:
        def post(path, body):
            print(json.dumps(dict(op='POST', path=path, body=body, scope='client:'+name)),
                  file=proc.stdin, flush=True)
            return json.loads(proc.stdout.readline())

        for name, items in examples():
            if selected and name not in selected:
                continue
            path = '/v1/conversations'
            blank = post(path, {})
            assert blank['status'] == 200
            for method in ('create', 'append'):
                if method == 'append' and name == 'legacy':
                    row = read(ORIGIN)['native']['records']['seal']['replay']
                else:
                    target = path if method == 'create' else path+'/'+blank['value']['id']+'/items'
                    row = post(target, dict(items=items))
                if row['status'] not in (200, 400): print(name, method, row['status'], row['code'], row['message'])
                result = dict(status=row['status'], code=row['code'], message=row['message'],
                              param=(row['value'] or {}).get('param'), items=identity(items))
                if row['status'] == 200 and method == 'append':
                    result['errors'] = [identity(item.get('error')) for item in row['value']['data']
                                        if item.get('type') == 'mcp_call']
                results[method+'/'+name] = result
        proc.stdin.close()
        assert proc.wait(timeout=10) == 0
    return results


def compare(selected=()):
    from tools.serve_protocol.check_contract import Validator, load_validators
    d = json.loads((ROOT/'docs/serve-application-v1.schema.json').read_bytes())['$defs']
    checked = load_validators()
    routes = {key: checked[key] for key in ('conversation_create','conversation_items_create','responses','input_tokens')}
    for name in ('response_compact','agent_history_response_create','agent_history_response_compact',
                 'agent_history_input_tokens_request'):
        routes[name] = Validator({'$defs': d, '$ref': '#/$defs/'+name})
    results = {}
    for name, items in examples():
        if selected and name not in selected:
            continue
        token = identity(items)
        for route, validator in routes.items():
            body = dict(items=items) if route.startswith('conversation') else dict(model='cpu', input=items)
            err = next(validator.iter_errors(body), None)
            assert token == identity(items)
            results[route+'/'+name] = dict(items=token, accepted=err is None,
                                           path=list(err.absolute_path) if err is not None else [])
    return results


if __name__ == '__main__':
    phase = sys.argv[1]
    selected = set(sys.argv[2:])
    with (WORK/(phase+'.json')).open('x') as dest:
        results = native(selected) if phase.startswith('native') else resolve() if phase == 'resolve' else compare(selected)
        json.dump(results, dest)
    print(phase, len(results))
