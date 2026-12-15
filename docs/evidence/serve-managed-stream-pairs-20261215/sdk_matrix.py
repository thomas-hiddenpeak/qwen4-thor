"""SDK transport fixtures. All calls stay in the mock transports."""
from concurrent.futures import ThreadPoolExecutor
import copy
import json
from pathlib import Path
import subprocess
import sys


def cases(text):
    suite = {}
    for line in text.splitlines():
        source = json.loads(line)
        wire = source['sse']
        events = [json.loads(s[6:]) for s in wire.splitlines() if s.startswith('data: ')]
        name = source['name']
        mixed = source['mixed']
        label = name + ('-mixed' if mixed else '-hosted')
        resource = source['resource']
        assert events[-1]['response'] == resource
        request = dict(model='native-cpu', input='record', session='session_test',
                       stream=True, parallel_tool_calls=False, max_tool_calls=1)
        if mixed:
            request['tools'] = [dict(type='function', name=name)]
        entry = dict(cursor=True, id=resource['id'], request=request, stream=wire,
                     saved=json.dumps(resource, ensure_ascii=False))
        suite[label] = entry
        if mixed:
            continue
        # Interrupt after the opening of the function_call_output item.
        prefix = wire.split('event: response.output_item.done')[0:2]
        partial = 'event: response.output_item.done'.join(prefix)
        assert partial.endswith('\r\n\r\n') and '"function_call_output"' in partial
        suite[label + '-recover'] = dict(entry, stream=partial)
        conflict = copy.deepcopy(resource)
        conflict['output'][1]['call_id'] = 'call_other'
        suite[label + '-mismatch'] = dict(entry, stream=partial, saved=json.dumps(conflict))
        changed = copy.deepcopy(events)
        first = next(e for e in changed if e['type'] == 'response.output_item.added'
                     and e['item']['type'] == 'function_call_output')
        first['item']['output'] = '{"error":"other"}'
        body = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n' for e in changed)
        suite[label + '-bad-prefix'] = dict(entry, stream=body)
    assert len(suite) == 25
    return suite


def controls(source):
    sys.path.insert(0, str(source))
    from replay import fixtures
    return {k: v for k, v in fixtures().items() if k.endswith('/checkpoint')}


def run(work, plan, variant):
    readers = work.parents[1] / 'tools/serve_responses'
    if variant == 'archive':
        readers = work / 'client/tools/serve_responses'
        samples = controls(work.parents[1] / 'docs/evidence/serve-responses-lifecycle-20261215')
    else:
        samples = cases((work/'records.jsonl').read_text())
    payload = json.dumps(samples).encode()
    def call(pair):
        name, sdk = pair
        module = lambda ext: work/('old.'+ext) if variant == 'old' else readers/('stream_client.'+ext)
        cmd = ([sdk, '-IBWignore', work/'python.py', module('py')] if name.startswith('python-')
               else [plan['node'], work/'node.mjs', sdk, module('mjs')])
        output = subprocess.run(cmd, input=payload, capture_output=True, timeout=45)
        if output.returncode:
            (work/(name+'-'+variant+'.err')).write_bytes(output.stderr)
            raise ValueError(name)
        obj = json.loads(output.stdout)
        assert name.endswith('-'+obj['version'])
        return name, obj['cases']
    with ThreadPoolExecutor(3) as pool:
        result = dict(pool.map(call, sorted(plan['sdks'].items())))
    (work/(variant+'.json')).write_text(json.dumps(result, ensure_ascii=False)+'\n')
    for key, data in result.items():
        print(key, sum(r[0]=='completed' for v in data.values() for r in v.values()))


if __name__ == '__main__':
    run(Path(__file__).resolve().parent, json.loads(Path(sys.argv[1]).read_bytes()), sys.argv[2])
