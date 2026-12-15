"""Exercise six local SDK versions against the same stored citation controls."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import copy
import json
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2] if HERE.parent.name == 'evidence' else HERE.parents[1]
sys.path.insert(0, str(ROOT / 'docs/evidence/serve-response-replay-content-20261215'))
from citations import pairs
from check import records


def cases():
    suite = {}
    def entry(name, row, after=-1, until=None):
        r = row['response']
        request = {k: r[k] for k in ('model', 'store', 'parallel_tool_calls', 'tools', 'tool_choice')}
        request.update(input='record', stream=True)
        body = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e, ensure_ascii=False) +
                       '\r\n\r\n' for e in row['events'][after+1:until])
        suite[name] = dict(cursor=True, id=r['id'], request=request, stream=body,
                           after=after, saved=json.dumps(r, ensure_ascii=False))
    original = next(row for name,row,_ in records() if name == 'file-hidden')
    entry('original', original)
    for name, row, source in pairs():
        pos = source['changed']
        entry(name, row)
        entry(name+'-lookup', row, until=pos+1)
        entry(name+'-annotation', row, after=pos-1)
        entry(name+'-tail', row, after=pos)
        if name != 'visible':
            continue
        entry('text-prefix', row, until=pos)
        entry('after-text', row, after=pos-2)
        entry('tail-lookup', row, after=pos, until=77)
        for key, patch in [('changed-file', dict(file_id='other')),
                           ('wrong-index', dict(index=205))]:
            changed=copy.deepcopy(row)
            changed['events'][pos]['annotation'].update(patch)
            entry(key, changed)
        changed=copy.deepcopy(row)
        changed['events'][pos+1]['delta']='xx'
        entry('changed-tail', changed, after=pos-1)
        changed=copy.deepcopy(row)
        changed['events'][pos]['annotation_index']=1
        entry('skipped', changed, until=pos+1)
    return suite


def speakers():
    row = json.loads((HERE / 'speakers.json').read_bytes())
    resource = row['response']
    events = [json.loads(line[6:]) for line in row['sse'].splitlines() if line.startswith('data: ')]
    assert events[-1]['response'] == resource
    request = dict(model='native-cpu', input='record', session='session_test',
                   stream=True, parallel_tool_calls=False)
    suite = {}
    def add(name, frames, after=-1, until=None, saved=resource):
        wire = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e, ensure_ascii=False) +
                       '\r\n\r\n' for e in frames[after+1:until])
        suite[name] = dict(cursor=True, id=resource['id'], request=request, stream=wire,
                           after=after, saved=json.dumps(saved, ensure_ascii=False))
    add('agents', events)
    add('agents-lookup', events, until=11)
    add('agents-tail', events, after=9)
    add('agents-span', events, after=3, until=7)
    for key, i in [('source', 4), ('refusal', 10), ('parent', 16)]:
        changed = copy.deepcopy(events)
        changed[i]['agent'] = {'agent_name':'other'}
        add('agent-'+key, changed)
    changed = copy.deepcopy(events)
    del changed[12]['agent']
    add('agent-missing', changed, after=9)
    changed = copy.deepcopy(events)
    changed[7]['item']['agent']['agent_name'] = 'other'
    add('agent-item', changed)
    changed = copy.deepcopy(events)
    changed[-1]['response']['output'][1]['agent']['agent_name'] = 'other'
    add('agent-terminal', changed)
    add('agent-stored', events, after=9, until=11, saved=changed[-1]['response'])
    return suite


def run(work, plan, variant):
    readers = ROOT / 'tools/serve_responses'
    if variant == 'archive':
        readers = work / 'client/tools/serve_responses'
    payload = json.dumps(speakers() if variant.endswith('-agent') else
                         cases() | speakers() if variant == 'archive' else cases()).encode()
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
