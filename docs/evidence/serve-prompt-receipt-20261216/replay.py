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
    assert (folder/'background-replay.wire').read_bytes() == (folder/'background-tool.wire').read_bytes()
    result = {}
    for source in ('second', 'explicit-first', 'background-tool'):
        body = json.loads((folder/(source+'.request.json')).read_bytes())['request']
        raw = (folder/(source+'.wire')).read_bytes().decode()
        events = raw.split('\r\n\r\n')
        assert not events[-1]
        parts = [json.loads(event.split('data: ',1)[1]) for event in events[:-1]]
        final = parts[-1]['response']
        reply = final['prompt']
        position = 2 if source=='background-tool' else 1
        assert parts[position]['type'] == 'response.in_progress'
        assert all(p['sequence_number']==i for i,p in enumerate(parts))
        partial = '\r\n\r\n'.join(events[:-2])+'\r\n\r\n'
        tail = '\r\n\r\n'.join(events[position+1:])
        assert raw == partial+events[-2]+'\r\n\r\n'
        for case in ['version','id','variables','missing']:
            last = deepcopy(parts[-1])
            snapshot = last['response']
            if case == 'missing':
                del snapshot['prompt']
            elif case == 'variables':
                if 'variables' in reply:
                    snapshot['prompt']['variables']['context']['text'] += '!'
                else:
                    snapshot['prompt']['variables'] = dict(injected='x')
            elif case == 'version':
                snapshot['prompt']['version'] = '1' if reply['version']=='2' else '2'
            else:
                snapshot['prompt']['id'] = 'prompt_other'
            amended = tail.removesuffix(events[-2]+'\r\n\r\n')
            amended += 'event: response.completed\r\ndata: '+json.dumps(last)+'\r\n\r\n'
            result[source+'.'+case] = dict(request=body, id=final['id'], position=position,
                version=reply['version'], last=parts[-1]['sequence_number'],
                tools=[i['name'] for i in final['output'] if i['type']=='function_call'],
                steps=[[200,partial],[200,json.dumps(snapshot)],[200,amended],[200,tail]])
    return result


def run(config, root):
    payload = json.dumps(samples(root)).encode()
    source = root / 'tools/serve_responses'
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
    print(json.dumps(run(json.loads(Path(sys.argv[1]).read_bytes()), HERE.parents[2]),indent=2))
