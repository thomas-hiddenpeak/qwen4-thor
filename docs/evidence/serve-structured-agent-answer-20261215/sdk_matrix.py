"""Compare agent/parent boundaries on complete streams, stored recovery and suffixes."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2] if HERE.parent.name == 'evidence' else HERE.parents[1]


def cases():
    suite = {}
    for line in (HERE / 'fixed.jsonl').read_text().splitlines():
        row = json.loads(line)
        response = row['response']
        events = [json.loads(s[6:]) for s in row['sse'].splitlines() if s.startswith('data: ')]
        assert events[-1]['response'] == response
        assert events[7]['type'] == 'response.output_item.done' and events[7]['item']['agent']
        for label, after, end in [('', -1, None), ('-recover', -1, 8), ('-tail', 7, None)]:
            wire = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e, ensure_ascii=False)+
                           '\r\n\r\n' for e in events[after+1:end])
            suite[row['name']+label] = dict(id=response['id'], request=row['request'], stream=wire,
                                            after=after, saved=json.dumps(response, ensure_ascii=False))
    return suite
def dispatch():
    suite = {}
    for name, row in json.loads((HERE / 'records.json').read_bytes()).items():
        response, events = row['response'], row['events']
        # Public agent output has the required empty logprobs array.
        projected = json.loads(json.dumps(response))
        receipt = projected['output'][1]['output'][0]
        assert 'logprobs' not in receipt
        receipt['logprobs'] = []
        assert events[-1]['response'] == projected
        response = projected
        assert events[11]['item']['agent']['agent_name'] == 'root/reader'
        for label, after, end in [('', -1, None), ('-recover', -1, 15), ('-tail', 11, None)]:
            wire = ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e, ensure_ascii=False)+
                           '\r\n\r\n' for e in events[after+1:end])
            suite[name+label] = dict(id=response['id'], request=dict(row['request'],model=response['model']),
                                     stream=wire, after=after, saved=json.dumps(response, ensure_ascii=False))
    return suite


def run(work, plan, variant):
    readers = ROOT / 'tools/serve_responses'
    if variant in ("archive", "dispatch"):
        readers = work / 'client/tools/serve_responses'
    payload = json.dumps(dispatch() if variant == "dispatch" else cases()).encode()
    def call(pair):
        name, sdk = pair
        module = lambda ext: work/('old.'+ext) if variant.startswith('old') else readers/('stream_client.'+ext)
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
    run(HERE, json.loads(Path(sys.argv[1]).read_bytes()), sys.argv[2])
