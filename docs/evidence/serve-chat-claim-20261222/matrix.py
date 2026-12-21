"""Check the original Chat tool stream before a lookup and offline reopening."""
import asyncio
from copy import deepcopy
import gzip
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path.cwd()
HERE = ROOT/'docs/evidence/serve-chat-lookup-errors-20261221'
spec = importlib.util.spec_from_file_location('source',HERE/'matrix.py')
source = importlib.util.module_from_spec(spec)
spec.loader.exec_module(source)
lookup = source.lookup


def variants(rec):
    rows = [json.loads(s[6:]) for s in rec.wire['tool-first'].split('\r\n\r\n')[:-2]]
    assert len(rows)==4 and rows[-1]['usage']
    def data(events, done=True):
        raw = ''.join('data: '+json.dumps(row)+'\r\n\r\n' for row in events)
        return raw + ('data: [DONE]\r\n\r\n' if done else '')
    other = deepcopy(rows)
    other[1]['choices'][0]['delta']['tool_calls'][0]['id'] = 'call_other'
    refusal = deepcopy(rows)
    refusal[1]['choices'][0]['delta'] = {'refusal':'fixture service detail'}
    refusal[2]['choices'][0]['finish_reason'] = 'stop'
    split = deepcopy(rows)
    split[1]['choices'][0]['delta']['tool_calls'][0]['function']['arguments'] = '{'
    second = deepcopy(split[1])
    second['choices'][0]['delta'] = dict(tool_calls=[dict(index=0,function=dict(arguments='}'))])
    split.insert(2,second)
    prefix = data(split[:2],False)
    return {'call':data(other),'refusal':data(refusal),
            'arguments':prefix.replace('"arguments": "{"','"arguments": "["'),
            'prefix':prefix,'split':data(split)}


async def pair(node, asynchronous, structured, node_first):
    rec = source.sample(structured,'empty')
    rec.wire['tool-first'] = rec.wire['tool-lookup']
    rec.wire['answer-first'] = '{'
    cases = variants(rec)
    assert cases['arguments'] != cases['prefix']
    trace = {}
    with tempfile.TemporaryDirectory(dir=ROOT/'.q4t-work') as tmp, source.watch(rec.options['record']) as poll:
        op = Path(tmp)/'query'
        async def submit(label, start=False):
            turn = 'start' if start else 'resume'
            if node_first == start:
                packet = dict(directory=str(op),settings=rec.options,caps=rec.caps,turn=turn,
                              wire=rec.wire,requests=rec.requests)
                wire = subprocess.run(['node',HERE/'peer.mjs',node],input=json.dumps(packet),
                                      stdout=subprocess.PIPE,text=True,check=True,timeout=20)
                step = json.loads(wire.stdout)
            else:
                step = await source.python_peer(rec,op,turn,asynchronous)
            reads = poll()
            assert reads==([32,16] if start else [])
            intent = lookup._load(op/'intent')
            assert all(k==(intent['call']['key'] if name.startswith('tool') else intent['answer_key'])
                       for name,k in step['methods'])
            step['methods'] = [name for name,_ in step['methods']]
            trace[label] = dict(step,reads=reads,final=(op/'final').exists())

        await submit('start',True)
        intent = lookup._load(op/'intent')
        assert intent['version']=='chat-release-v4'
        path = op/'received'
        path.rename(Path(tmp)/'original')
        # Reuse one interrupted operation, restoring the exact original
        # pre-answer state between trials, including a stale baseline proof.
        original = {p:p.read_bytes() for p in op.iterdir()}
        for stage in ('interrupted','offline'):
            for key, stream in cases.items():
                capture = lookup._ChatEvents(op,intent)
                capture.create()
                for line in stream.encode().splitlines(keepends=True):
                    capture(line)
                before = {p:p.read_bytes() for p in op.iterdir()}
                label = stage+'-'+key
                await submit(label)
                if stage=='offline' or not trace[label]['final']:
                    assert before=={p:p.read_bytes() for p in op.iterdir()}
                if trace[label]['final']:
                    proof = lookup._load(op/'final')['answer']
                    assert proof['sha256']==rec.options['sha256']
                    assert proof['call_id']==lookup._load(op/'claim')['call_id']
                path.unlink()
                if stage=='interrupted' and key!='split':
                    for p in (op/'answer-history',op/'answer-tip',op/'final'):
                        if p.exists() and (p not in original or p.read_bytes()!=original[p]):
                            p.rename(Path(tmp)/(label+'-'+p.name))
                            if p in original:
                                lookup.store.write_new(p,original[p])
                    assert original=={p:p.read_bytes() for p in op.iterdir()}
        (Path(tmp)/'original').replace(path)
        await submit('original')
    return trace


async def exercise(i, node):
    groups = {}
    for structured in (False, True):
        for asynchronous in (False, True):
            node_first = bool(i//2) != asynchronous
            mode = 'async' if asynchronous else 'sync'
            key = '/'.join(('node-'+mode if node_first else mode+'-node','json' if structured else 'text'))
            groups[key] = await pair(node,asynchronous,structured,node_first)
    print(json.dumps(groups))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    if sys.argv[1]=='--run':
        asyncio.run(exercise(int(sys.argv[2]),sys.argv[3]))
    else:
        sdk = json.loads(Path(sys.argv[1]).read_bytes())
        results = {}
        for i, version in enumerate(('2.8.1','2.33.0','3.42.1','3.55.1')):
            name = 'python-'+version
            node = ('node-6.34.0','node-7.47.0')[i%2]
            proc = subprocess.run([sdk[name],'-IB',__file__,'--run',str(i),sdk[node]],
                                  stdout=subprocess.PIPE,text=True,check=True,timeout=160)
            results[name] = json.loads(proc.stdout)
            print(name,node,len(results[name]),flush=True)
        with Path(sys.argv[2]).open('xb') as output:
            output.write(gzip.compress(json.dumps(results,sort_keys=True).encode(),mtime=0))
