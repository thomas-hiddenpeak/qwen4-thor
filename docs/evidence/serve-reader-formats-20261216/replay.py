"""Exercise the SDK readers with archived native responses over in-process transports."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def samples(root):
    folder = root/'docs/evidence/serve-prompts-business-20261110'
    result = {}
    for source in ('background-tool', 'second'):
        tool = source == 'background-tool'
        body = json.loads((folder/(source+'.request.json')).read_bytes())['request']
        events = [json.loads(line[5:]) for line in (folder/(source+'.wire')).read_bytes().splitlines()
                  if line.startswith(b'data:')]
        final = events[-1]['response']
        position = 2 if tool else 1
        assert events[position]['type'] == 'response.in_progress'
        assert all(p['sequence_number']==i for i,p in enumerate(events))

        def encode(parts):
            return ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in parts)

        for key, good, bad in [
                ('date', '2000-02-29', '1900-02-29'),
                ('date-time', '2017-01-01T00:59:60+01:00', '2018-01-01T00:59:60+01:00'),
                ('time', '10:00:00Z', '24:00:00Z'),
                ('hostname', 'xn--ll-0ea', 'xn--0-ymc5o'),
                ('ipv4', '192.0.2.1', '192.0.2.01'),
                ('ipv6', '::1', '::1%eth0'),
                ('duration', 'P1Y1M1D', 'P1Y1D'),
                ('email', '"a@b"@example.com', 'a..b@example.com'),
                ('uuid', '01234567-89ab-cdef-0123-456789abcdef', '01234567-89ab-cdef-0123-456789abcdez'),
                ('pattern', 'docs/MODEL.md', 'docs/MODELXmd')]:
            request = deepcopy(body)
            rule = dict(type='string', **({'pattern':r'^docs/MODEL\.md$'} if key=='pattern' else {'format':key}))
            if tool:
                declarations = request['tools'] = deepcopy(final['tools'])
                declarations[0]['strict'] = True
                declarations[0]['parameters']['properties']['path'] = rule
                reason = 'Function arguments differ from declaration'
            else:
                schema = dict(type='object', properties=dict(value=rule),required=['value'],additionalProperties=False)
                request['text'] = dict(format=dict(type='json_schema',name='result',strict=True,schema=schema))
                reason = 'Structured response fields differ from request'

            def render(value):
                frames = deepcopy(events)
                # Keep the complete event order and all fragments consistent with the new value.
                # A mismatch at the item/terminal level must not mask a schema failure.
                for frame in frames:
                    if 'response' in frame:
                        field = 'tools' if tool else 'text'
                        frame['response'][field] = request[field]
                deltas = [e for e in frames if e['type'].endswith('.delta')]
                if tool:
                    raw = json.dumps(dict(json.loads(final['output'][0]['arguments']),path=value))
                    frames[-3]['arguments'] = frames[-2]['item']['arguments'] = raw
                    frames[-1]['response']['output'][0]['arguments'] = raw
                else:
                    raw = json.dumps(dict(value=value))
                    frames[-4]['text'] = frames[-3]['part']['text'] = raw
                    frames[-2]['item']['content'][0]['text'] = raw
                    frames[-1]['response']['output'][0]['content'][0]['text'] = raw
                n = len(deltas)
                for i, delta in enumerate(deltas):
                    delta['delta'] = raw[i*len(raw)//n:(i+1)*len(raw)//n]
                    assert delta['delta']
                return frames

            valid, invalid = render(good), render(bad)
            result[source+'.'+key] = dict(request=request,id=final['id'],position=position,
                version=final['prompt']['version'],last=len(events)-1,reason=reason,
                tools=[i['name'] for i in final['output'] if i['type']=='function_call'],
                steps=[[200,encode(invalid[:position+1])],[200,json.dumps(invalid[-1]['response'])],
                       [200,encode(invalid[position+1:])],[200,encode(valid[position+1:])]])
    return result

def run(config, root, package):
    payload = json.dumps(samples(root)).encode()
    source = package / 'tools/serve_responses'
    def execute(name):
        sdk = config['sdks'][name]
        cmd = ([config['node'], HERE/'sdk.mjs', sdk, source] if name.startswith('node-')
               else [sdk, '-IBWignore', HERE/'sdk.py', source])
        result = subprocess.run(cmd, input=payload, timeout=70, capture_output=True)
        if result.returncode:
            print(name, result.stderr.decode()[-1100:], file=sys.stderr)
            return {'error':result.returncode}
        return json.loads(result.stdout)
    names = sorted(config['sdks'])
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = dict(zip(names,pool.map(execute,names)))
    return dict(network=False,payload=hashlib.sha256(payload).hexdigest(),results=rows)


if __name__=='__main__':
    print(json.dumps(run(json.loads(Path(sys.argv[1]).read_bytes()), HERE.parents[1], HERE/'client'),indent=2))
